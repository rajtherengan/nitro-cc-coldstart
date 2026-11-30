#!/usr/bin/env python3
"""
Attestation-gated key release: positive AND negative checks.

Shows that the KMS key policy admits the approved images and refuses
everything else, rather than only showing that decryption can succeed.

    python3 bench/attest_checks.py \
        --allow enclave/app.eif,enclave/app_slim.eif \
        --deny  enclave/app_slim_mod.eif \
        --parent-check

For each EIF: launch it (not in debug mode), connect over vsock, send `init`
with the wrapped data key and the instance-role credentials, record whether
KMS released the key, terminate. --parent-check also calls kms:Decrypt
directly from the parent with the same credentials and no attestation.

Outcome per check: RELEASED (key unwrapped), DENIED (KMS refused: the error
names AccessDenied / not authorized), or ERROR (anything else: a launch,
proxy or tool failure, which proves nothing either way). A check passes only
if the outcome matches the expectation.

Writes bench/attest_<stamp>.md and .json. Run scripts/48_attestation_checks.sh
for the full procedure (build the modified image, set the policy, run this).
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
import socket
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from common.protocol import recv_frame, send_frame  # noqa: E402
from parent.gateway import instance_credentials  # noqa: E402

DENY_MARKERS = ("AccessDenied", "not authorized", "AccessDeniedException")


def classify(ok: bool, text: str) -> str:
    if ok:
        return "RELEASED"
    if any(m in text for m in DENY_MARKERS):
        return "DENIED"
    return "ERROR"


def pcr0_of(eif: str) -> str:
    out = subprocess.run(["nitro-cli", "describe-eif", "--eif-path", eif],
                         capture_output=True, text=True)
    try:
        return json.loads(out.stdout)["Measurements"]["PCR0"]
    except Exception:
        return "unknown"


def enclave_check(eif: str, args, wrapped: str) -> dict:
    subprocess.run(["nitro-cli", "terminate-enclave", "--all"], capture_output=True)
    time.sleep(1)
    r = subprocess.run(["nitro-cli", "run-enclave", "--eif-path", eif,
                        "--cpu-count", str(args.cpus), "--memory", str(args.memory),
                        "--enclave-cid", str(args.cid)], capture_output=True, text=True)
    if r.returncode != 0:
        return {"ok": False, "text": "launch failed: " + (r.stdout + r.stderr)[-400:]}
    deadline = time.monotonic() + 120
    sock = None
    while time.monotonic() < deadline:
        try:
            sock = socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM)
            sock.settimeout(30)
            sock.connect((args.cid, 5005))
            break
        except OSError:
            sock.close()
            sock = None
            time.sleep(0.05)
    if sock is None:
        return {"ok": False, "text": "no vsock connection within 120 s"}
    try:
        send_frame(sock, {"op": "init", "wrapped_key": wrapped,
                          "creds": instance_credentials()})
        resp = recv_frame(sock)
    except Exception as e:  # the Python image drops the connection on some errors
        resp = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    finally:
        sock.close()
        subprocess.run(["nitro-cli", "terminate-enclave", "--all"], capture_output=True)
    return {"ok": bool(resp.get("ok")), "text": str(resp.get("error", ""))[-600:]}


def parent_check(wrapped: str, region: str) -> dict:
    with tempfile.NamedTemporaryFile(suffix=".bin", delete=False) as f:
        f.write(base64.b64decode(wrapped))
        path = f.name
    try:
        r = subprocess.run(["aws", "kms", "decrypt", "--region", region,
                            "--ciphertext-blob", f"fileb://{path}",
                            "--query", "KeyId", "--output", "text"],
                           capture_output=True, text=True)
    finally:
        os.unlink(path)
    return {"ok": r.returncode == 0, "text": (r.stderr or r.stdout).strip()[-600:]}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--allow", default="", help="EIFs whose PCR0 the policy approves")
    ap.add_argument("--deny", default="", help="EIFs whose PCR0 it does not approve")
    ap.add_argument("--parent-check", action="store_true")
    ap.add_argument("--wrapped-key-file", default="kms/wrapped_key.b64")
    ap.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"))
    ap.add_argument("--memory", type=int, default=3072)
    ap.add_argument("--cpus", type=int, default=2)
    ap.add_argument("--cid", type=int, default=16)
    args = ap.parse_args()

    wrapped = open(args.wrapped_key_file).read().strip()
    checks = []
    for eif in [e for e in args.allow.split(",") if e]:
        checks.append(("enclave", eif, "RELEASED"))
    for eif in [e for e in args.deny.split(",") if e]:
        checks.append(("enclave", eif, "DENIED"))
    if args.parent_check:
        checks.append(("parent", "parent instance, no attestation", "DENIED"))

    results = []
    for kind, what, expect in checks:
        print(f"-> {what} (expect {expect})", flush=True)
        r = enclave_check(what, args, wrapped) if kind == "enclave" \
            else parent_check(wrapped, args.region)
        outcome = classify(r["ok"], r["text"])
        results.append({"check": what, "pcr0": pcr0_of(what) if kind == "enclave" else "",
                        "expected": expect, "observed": outcome,
                        "pass": outcome == expect, "detail": r["text"]})
        print(f"   {outcome}  {'PASS' if outcome == expect else 'FAIL'}", flush=True)

    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M")
    base = f"bench/attest_{stamp}"
    json.dump(results, open(base + ".json", "w"), indent=1)
    L = [f"# Attestation checks {stamp}", "",
         "| check | PCR0 (first 16) | expected | observed | result |", "|---|---|---|---|---|"]
    for r in results:
        L.append(f"| {r['check']} | {r['pcr0'][:16]} | {r['expected']} | {r['observed']} | "
                 f"{'PASS' if r['pass'] else 'FAIL'} |")
    L += ["", "Details (error text, trimmed):", ""]
    L += [f"- **{r['check']}**: {r['detail'] or '(none)'}" for r in results]
    open(base + ".md", "w").write("\n".join(L) + "\n")
    print("\n".join(L[:len(results) + 4]))
    print(f"wrote {base}.md / .json")
    sys.exit(0 if all(r["pass"] for r in results) else 1)


if __name__ == "__main__":
    main()
