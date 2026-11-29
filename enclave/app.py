#!/usr/bin/env python3
"""
Runs INSIDE the Nitro Enclave.

Boot sequence, and what each step costs you (measure these separately -- they
are one-time, and folding them into per-request latency is the most common way
people report wrong numbers):

  1. EIF load + kernel boot          ~4-12 s   depends on image size
  2. NSM attestation document        ~5-20 ms  /dev/nsm ioctl
  3. KMS Decrypt with Recipient      ~40-150 ms  one network round trip via
                                     vsock-proxy, gated on PCR0
  4. steady-state request serving    <-- this is what the benchmark measures

The enclave has no network, no persistent storage, and no interactive access.
vsock is the only way in or out. That is the isolation guarantee, and it is
also why every dependency has to be baked into the image.
"""

from __future__ import annotations

# Boot timestamps for the phase-level cold-start study (bench/coldstart_phases.py).
# CLOCK_BOOTTIME starts at zero when the guest kernel's clock starts, so these
# split "host-side launch" from "inside the guest" without needing debug mode.
# Taken before the heavy imports on purpose.
import time as _t
_T_PY_START = _t.clock_gettime(_t.CLOCK_BOOTTIME)

import base64
import os
import socket
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from common.protocol import listen_socket, recv_frame_timed, send_frame  # noqa: E402
from common.workload import handle_staged  # noqa: E402

REGION = os.environ.get("AWS_REGION", "us-east-1")
KMS_PROXY_PORT = os.environ.get("KMS_PROXY_PORT", "8000")
DEV_MODE = os.environ.get("DEV_MODE") == "1"

_T_IMPORTS_DONE = time.clock_gettime(time.CLOCK_BOOTTIME)

_state: dict = {"data_key": None, "boot_ms": {}}
_BOOT: dict = {
    "py_start_s": _T_PY_START,
    "imports_done_s": _T_IMPORTS_DONE,
    "listen_s": None,
}

# Kernel log lines that mark boot phases. Matched as substrings.
_KMSG_MARKERS = (
    "Linux version",
    "Unpacking initramfs",
    "Trying to unpack rootfs",
    "Freeing initrd memory",
    "Freeing unused kernel",
    "Run /init",
    "crng init done",
    "nsm",
)


def _proc_start_s() -> float | None:
    """This process's start time, seconds since guest boot (10 ms resolution)."""
    try:
        with open("/proc/self/stat") as f:
            fields = f.read().rsplit(")", 1)[1].split()
        return int(fields[19]) / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError):
        return None


def _read_kmsg() -> list[tuple[float, str]]:
    """Every record in the kernel ring buffer as (seconds since boot, text).
    Best effort: returns [] if /dev/kmsg is not readable."""
    out: list[tuple[float, str]] = []
    try:
        fd = os.open("/dev/kmsg", os.O_RDONLY | os.O_NONBLOCK)
    except OSError:
        return out
    try:
        while True:
            try:
                rec = os.read(fd, 8192).decode(errors="replace")
            except BlockingIOError:
                break
            except OSError:  # EPIPE when a record was overwritten; keep going
                continue
            if not rec:
                break
            head, _, msg = rec.partition(";")
            parts = head.split(",")
            if len(parts) >= 3:
                out.append((int(parts[2]) / 1e6, msg.split("\n", 1)[0]))
    finally:
        os.close(fd)
    return out


def boot_info(full_kmsg: bool = False) -> dict:
    kmsg = _read_kmsg()
    markers = {}
    for ts, msg in kmsg:
        for m in _KMSG_MARKERS:
            if m in msg and m not in markers:
                markers[m] = ts
    info = {
        "ok": True,
        "now_s": time.clock_gettime(time.CLOCK_BOOTTIME),
        "proc_start_s": _proc_start_s(),
        **_BOOT,
        "kmsg_markers": markers,
        "kmsg_last_s": kmsg[-1][0] if kmsg else None,
        "kmsg_count": len(kmsg),
    }
    if full_kmsg:
        info["kmsg"] = kmsg
    return info


def log(msg: str) -> None:
    # Only visible via `nitro-cli console`, and only in --debug-mode.
    print(f"[enclave] {msg}", flush=True)


# --------------------------------------------------------------------------- #
# attestation-gated key release
# --------------------------------------------------------------------------- #
def kms_decrypt(ciphertext_b64: str, creds: dict) -> bytes:
    """Unwrap the data key through KMS, gated on this enclave's PCR values.

    kmstool_enclave_cli builds the NSM attestation document, sends it as the
    Recipient parameter, and KMS returns the plaintext encrypted to the public
    key inside that document. The key policy condition
    kms:RecipientAttestation:PCR0 is what makes this refuse for any other image.

    Credentials come from the parent (instance role via IMDSv2) -- the enclave
    cannot reach IMDS itself.
    """
    if DEV_MODE:
        # Laptop path. Deterministic key so you can develop without AWS.
        log("DEV_MODE: skipping KMS, using a fixed test key")
        return b"\x00" * 32

    cmd = [
        "/app/kmstool_enclave_cli", "decrypt",
        "--region", REGION,
        "--proxy-port", KMS_PROXY_PORT,
        "--aws-access-key-id", creds["AccessKeyId"],
        "--aws-secret-access-key", creds["SecretAccessKey"],
        "--aws-session-token", creds["Token"],
        "--ciphertext", ciphertext_b64,
    ]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if out.returncode != 0:
        raise RuntimeError(f"KMS decrypt failed: {out.stderr.strip()}")
    for line in out.stdout.splitlines():
        if line.startswith("PLAINTEXT: "):
            return base64.b64decode(line.split("PLAINTEXT: ", 1)[1])
    raise RuntimeError(f"unexpected kmstool output: {out.stdout[:200]}")


# --------------------------------------------------------------------------- #
# request loop
# --------------------------------------------------------------------------- #
def serve_connection(conn: socket.socket) -> None:
    """One long-lived connection, many requests. Reconnecting per request adds
    a full vsock handshake to every measurement -- don't."""
    try:
        while True:
            req, frame_us = recv_frame_timed(conn)
            t0 = time.perf_counter()

            if req.get("op") == "init":
                try:
                    key = kms_decrypt(req["wrapped_key"], req.get("creds", {}))
                except Exception as e:  # report, don't drop the connection
                    send_frame(conn, {"ok": False,
                                      "error": f"{type(e).__name__}: {e}"[:300]})
                    continue
                _state["data_key"] = key
                _state["boot_ms"]["kms_unwrap"] = (time.perf_counter() - t0) * 1000
                send_frame(conn, {
                    "ok": True,
                    "kms_unwrap_ms": round(_state["boot_ms"]["kms_unwrap"], 2),
                })
                log(f"data key unwrapped in "
                    f"{_state['boot_ms']['kms_unwrap']:.1f} ms")
                continue

            if req.get("op") == "boot_info":
                send_frame(conn, boot_info(bool(req.get("full_kmsg"))))
                continue

            if _state["data_key"] is None:
                send_frame(conn, {"ok": False, "error": "not initialized"})
                continue

            resp, stages = handle_staged(_state["data_key"], req)
            # Server-side service time, excluding transport. Subtract this from
            # the client-observed number to isolate vsock cost.
            resp["service_us"] = round((time.perf_counter() - t0) * 1e6, 1)
            if stages:
                stages["frame_decode_us"] = round(frame_us, 1)
                resp["stages_us"] = stages
            send_frame(conn, resp)
    except (ConnectionError, OSError):
        pass
    finally:
        conn.close()


def main() -> None:
    log(f"starting, pid={os.getpid()}")
    srv = listen_socket()
    _BOOT["listen_s"] = time.clock_gettime(time.CLOCK_BOOTTIME)
    log("listening on vsock" if not DEV_MODE else "listening on tcp (dev)")
    while True:
        conn, _ = srv.accept()
        threading.Thread(target=serve_connection, args=(conn,), daemon=True).start()


if __name__ == "__main__":
    main()
