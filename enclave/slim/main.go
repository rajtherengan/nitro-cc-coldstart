// slim: a minimal enclave server for the cold-start reduction experiment.
//
// Speaks the same wire protocol as enclave/app.py (4-byte big-endian length +
// JSON) and implements the ops the cold-start harness uses:
//
//	boot_info  guest CLOCK_BOOTTIME marks + kernel log markers (same fields as app.py)
//	init       attested KMS unwrap via /app/kmstool_enclave_cli (same as app.py)
//	ping       {"ok": true, "op": "ping"} once initialised
//
// The paper's aggregation workload is deliberately NOT implemented: this image
// exists to show how much of cold start is the image itself. Static binary,
// standard library only, so the image can be FROM scratch.
//
// Field naming: "py_start_s" and "imports_done_s" keep app.py's names so the
// analysis needs no changes; here they mean "main() entered" and "setup done".
package main

import (
	"bufio"
	"crypto/aes"
	"crypto/cipher"
	"encoding/base64"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"os"
	"math"
	"os/exec"
	"runtime"
	"runtime/debug"
	"runtime/metrics"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"syscall"
	"time"
	"unsafe"
)

const (
	afVsock      = 40         // AF_VSOCK
	vmaddrCIDAny = 0xFFFFFFFF // VMADDR_CID_ANY
	clockBoot    = 7          // CLOCK_BOOTTIME
	maxFrame     = 32 << 20
)

var (
	region       = env("AWS_REGION", "us-east-1")
	kmsProxyPort = env("KMS_PROXY_PORT", "8000")
	devMode      = os.Getenv("DEV_MODE") == "1"
	port         = env("ENCLAVE_PORT", "5005")
	transport    = env("TRANSPORT", "vsock")

	tMain, tSetup, tListen float64

	mu      sync.Mutex
	dataKey []byte
)

var kmsgMarkers = []string{
	"Linux version", "Unpacking initramfs", "Trying to unpack rootfs",
	"Freeing initrd memory", "Freeing unused kernel", "Run /init",
	"crng init done", "nsm",
}

func env(k, d string) string {
	if v := os.Getenv(k); v != "" {
		return v
	}
	return d
}

func logf(format string, a ...any) {
	fmt.Fprintf(os.Stderr, "[slim] "+format+"\n", a...)
}

// ---------------------------------------------------------------- clocks ---

func bootTime() float64 {
	var ts syscall.Timespec
	_, _, e := syscall.Syscall(syscall.SYS_CLOCK_GETTIME, clockBoot,
		uintptr(unsafe.Pointer(&ts)), 0)
	if e != 0 {
		return -1
	}
	return float64(ts.Sec) + float64(ts.Nsec)/1e9
}

// Process start in seconds since boot, from /proc/self/stat field 22
// (clock ticks; USER_HZ is 100 on x86-64 Linux).
func procStart() any {
	b, err := os.ReadFile("/proc/self/stat")
	if err != nil {
		return nil
	}
	s := string(b)
	i := strings.LastIndexByte(s, ')')
	if i < 0 {
		return nil
	}
	f := strings.Fields(s[i+1:])
	if len(f) < 20 {
		return nil
	}
	ticks, err := strconv.ParseFloat(f[19], 64)
	if err != nil {
		return nil
	}
	return ticks / 100
}

type kmsgRec struct {
	ts  float64
	msg string
}

// Every record in the kernel ring buffer. Best effort.
func readKmsg() []kmsgRec {
	fd, err := syscall.Open("/dev/kmsg", syscall.O_RDONLY|syscall.O_NONBLOCK, 0)
	if err != nil {
		return nil
	}
	defer syscall.Close(fd)
	var out []kmsgRec
	buf := make([]byte, 8192)
	for {
		n, err := syscall.Read(fd, buf)
		if err == syscall.EAGAIN {
			break
		}
		if err == syscall.EPIPE { // record overwritten; continue
			continue
		}
		if err != nil || n <= 0 {
			break
		}
		rec := string(buf[:n])
		head, msg, ok := strings.Cut(rec, ";")
		if !ok {
			continue
		}
		parts := strings.Split(head, ",")
		if len(parts) < 3 {
			continue
		}
		us, err := strconv.ParseFloat(parts[2], 64)
		if err != nil {
			continue
		}
		msg, _, _ = strings.Cut(msg, "\n")
		out = append(out, kmsgRec{us / 1e6, msg})
	}
	return out
}

func bootInfo(full bool) map[string]any {
	recs := readKmsg()
	markers := map[string]float64{}
	for _, r := range recs {
		for _, m := range kmsgMarkers {
			if _, seen := markers[m]; !seen && strings.Contains(r.msg, m) {
				markers[m] = r.ts
			}
		}
	}
	info := map[string]any{
		"ok":             true,
		"impl":           "slim",
		"now_s":          bootTime(),
		"proc_start_s":   procStart(),
		"py_start_s":     tMain,
		"imports_done_s": tSetup,
		"listen_s":       tListen,
		"kmsg_markers":   markers,
		"kmsg_count":     len(recs),
		"kmsg_last_s":    nil,
	}
	if len(recs) > 0 {
		info["kmsg_last_s"] = recs[len(recs)-1].ts
	}
	if full {
		all := make([][2]any, len(recs))
		for i, r := range recs {
			all[i] = [2]any{r.ts, r.msg}
		}
		info["kmsg"] = all
	}
	return info
}

// ------------------------------------------------------------------- KMS ---

func kmsDecrypt(ciphertext string, creds map[string]any) ([]byte, error) {
	if devMode {
		return make([]byte, 32), nil
	}
	str := func(k string) string { s, _ := creds[k].(string); return s }
	cmd := exec.Command("/app/kmstool_enclave_cli", "decrypt",
		"--region", region, "--proxy-port", kmsProxyPort,
		"--aws-access-key-id", str("AccessKeyId"),
		"--aws-secret-access-key", str("SecretAccessKey"),
		"--aws-session-token", str("Token"),
		"--ciphertext", ciphertext)
	var stdout, stderr strings.Builder
	cmd.Stdout, cmd.Stderr = &stdout, &stderr
	if err := cmd.Run(); err != nil {
		return nil, fmt.Errorf("KMS decrypt failed (%v): %s", err, errTail(stderr.String()))
	}
	for _, line := range strings.Split(stdout.String(), "\n") {
		if strings.HasPrefix(line, "PLAINTEXT: ") {
			return base64.StdEncoding.DecodeString(strings.TrimPrefix(line, "PLAINTEXT: "))
		}
	}
	return nil, fmt.Errorf("unexpected kmstool output: %.200s", stdout.String())
}

// kmstool logs a lot of [INFO]/[DEBUG] lines; keep the ones that explain a failure.
func errTail(s string) string {
	var keep []string
	for _, l := range strings.Split(s, "\n") {
		if l == "" || strings.Contains(l, "[INFO]") || strings.Contains(l, "[DEBUG]") ||
			strings.Contains(l, "[TRACE]") {
			continue
		}
		keep = append(keep, l)
	}
	out := strings.Join(keep, " | ")
	if len(out) > 1500 {
		out = out[len(out)-1500:]
	}
	return out
}

// ----------------------------------------------------------------- frames ---

// recvFrame returns the decoded frame and the time spent JSON-decoding it
// (microseconds); network wait is excluded.
func recvFrame(r io.Reader) (map[string]any, float64, error) {
	var hdr [4]byte
	if _, err := io.ReadFull(r, hdr[:]); err != nil {
		return nil, 0, err
	}
	n := binary.BigEndian.Uint32(hdr[:])
	if n > maxFrame {
		return nil, 0, fmt.Errorf("frame too large: %d", n)
	}
	body := make([]byte, n)
	if _, err := io.ReadFull(r, body); err != nil {
		return nil, 0, err
	}
	t0 := time.Now()
	var m map[string]any
	err := json.Unmarshal(body, &m)
	return m, us(time.Since(t0)), err
}

func us(d time.Duration) float64 { return float64(d.Nanoseconds()/100) / 10 }

func sendFrame(w io.Writer, v any) error {
	body, err := json.Marshal(v)
	if err != nil {
		return err
	}
	buf := make([]byte, 4+len(body))
	binary.BigEndian.PutUint32(buf, uint32(len(body)))
	copy(buf[4:], body)
	_, err = w.Write(buf)
	return err
}

// --------------------------------------------------------------- workload ---
// Port of common/workload.py. Kept functionally identical so a latency
// comparison against the Python image measures the runtime, not the work.

type record struct {
	Hba1c *float64 `json:"hba1c"`
}

// Python's round(x, n): correctly rounded decimal, ties to even on the exact
// binary value. strconv.FormatFloat rounds the same way.
func pyRound(x float64, n int) float64 {
	v, _ := strconv.ParseFloat(strconv.FormatFloat(x, 'f', n, 64), 64)
	return v
}

// unseal returns the records and the time of each stage (microseconds), with
// the same stage boundaries as common/workload.handle_staged.
func unseal(key []byte, env map[string]any) ([]record, map[string]any, error) {
	st := map[string]any{}
	t0 := time.Now()
	nb, _ := env["nonce"].(string)
	cb, _ := env["ct"].(string)
	nonce, err := base64.StdEncoding.DecodeString(nb)
	if err != nil {
		return nil, nil, fmt.Errorf("nonce: %w", err)
	}
	ct, err := base64.StdEncoding.DecodeString(cb)
	if err != nil {
		return nil, nil, fmt.Errorf("ct: %w", err)
	}
	t1 := time.Now()
	st["b64_us"] = us(t1.Sub(t0))
	block, err := aes.NewCipher(key)
	if err != nil {
		return nil, nil, err
	}
	gcm, err := cipher.NewGCM(block)
	if err != nil {
		return nil, nil, err
	}
	pt, err := gcm.Open(nil, nonce, ct, nil)
	if err != nil {
		return nil, nil, fmt.Errorf("decrypt: %w", err)
	}
	t2 := time.Now()
	st["decrypt_us"] = us(t2.Sub(t1))
	var recs []record
	if err := json.Unmarshal(pt, &recs); err != nil {
		return nil, nil, fmt.Errorf("records: %w", err)
	}
	st["records_decode_us"] = us(time.Since(t2))
	return recs, st, nil
}

func aggregate(recs []record) (map[string]any, error) {
	n := len(recs)
	if n == 0 {
		return map[string]any{"n": 0, "mean_hba1c": nil, "pct_above_6_5": nil}, nil
	}
	sum, above := 0.0, 0
	for i, r := range recs {
		if r.Hba1c == nil {
			return nil, fmt.Errorf("record %d has no hba1c", i)
		}
		sum += *r.Hba1c
		if *r.Hba1c > 6.5 {
			above++
		}
	}
	return map[string]any{
		"n":             n,
		"mean_hba1c":    pyRound(sum/float64(n), 4),
		"pct_above_6_5": pyRound(100*float64(above)/float64(n), 2),
	}, nil
}

func handle(key []byte, req map[string]any) map[string]any {
	if op, _ := req["op"].(string); op == "ping" {
		return map[string]any{"ok": true, "op": "ping"}
	}
	env, ok := req["envelope"].(map[string]any)
	if !ok {
		return map[string]any{"ok": false, "error": "missing envelope"}
	}
	recs, st, err := unseal(key, env)
	if err != nil {
		return map[string]any{"ok": false, "error": err.Error()}
	}
	t3 := time.Now()
	res, err := aggregate(recs)
	if err != nil {
		return map[string]any{"ok": false, "error": err.Error()}
	}
	st["aggregate_us"] = us(time.Since(t3))
	handled.Add(1)
	res["ok"] = true
	res["stages_us"] = st
	return res
}

// -------------------------------------------------------- runtime metrics ---
// rt_reset starts a measurement window; rt_stats returns what the Go runtime
// did since then (GC pauses, allocations per request, CPU split, scheduling
// latency). set_gc changes GOGC / the soft memory limit at run time, so the
// effect of GC on tail latency can be tested without rebuilding the image
// (which would change PCR0).

var handled atomic.Int64

var rtNames = []string{
	"/gc/cycles/total:gc-cycles",
	"/gc/heap/allocs:bytes",
	"/gc/heap/allocs:objects",
	"/cpu/classes/gc/total:cpu-seconds",
	"/cpu/classes/user:cpu-seconds",
	"/cpu/classes/idle:cpu-seconds",
	"/cpu/classes/total:cpu-seconds",
	"/sched/pauses/total/gc:seconds", // Go 1.22+
	"/gc/pauses:seconds",             // older name, same data
	"/sched/latencies:seconds",
}

type rtSnap struct {
	vals map[string]metrics.Value
	reqs int64
	t    time.Time
}

var (
	rtMu   sync.Mutex
	rtBase *rtSnap
)

func readRT() *rtSnap {
	have := map[string]bool{}
	for _, d := range metrics.All() {
		have[d.Name] = true
	}
	var samples []metrics.Sample
	for _, n := range rtNames {
		if have[n] {
			samples = append(samples, metrics.Sample{Name: n})
		}
	}
	metrics.Read(samples)
	snap := &rtSnap{vals: map[string]metrics.Value{}, reqs: handled.Load(), t: time.Now()}
	for _, sm := range samples {
		snap.vals[sm.Name] = sm.Value
	}
	return snap
}

func scalar(v metrics.Value) float64 {
	switch v.Kind() {
	case metrics.KindUint64:
		return float64(v.Uint64())
	case metrics.KindFloat64:
		return v.Float64()
	}
	return 0
}

// histDiff summarises the histogram of events between two snapshots:
// count, p50, p99 and max, each as the upper bound of its bucket (seconds).
func histDiff(a, b metrics.Value) map[string]any {
	ha, hb := a.Float64Histogram(), b.Float64Histogram()
	if len(ha.Counts) != len(hb.Counts) {
		return nil
	}
	diff := make([]uint64, len(hb.Counts))
	var total uint64
	for i := range hb.Counts {
		diff[i] = hb.Counts[i] - ha.Counts[i]
		total += diff[i]
	}
	upper := func(i int) float64 {
		u := hb.Buckets[i+1]
		if math.IsInf(u, 1) {
			return hb.Buckets[i]
		}
		return u
	}
	q := func(p float64) float64 {
		if total == 0 {
			return 0
		}
		target := uint64(math.Ceil(p * float64(total)))
		var c uint64
		for i, n := range diff {
			c += n
			if c >= target {
				return upper(i)
			}
		}
		return 0
	}
	mx := 0.0
	for i := len(diff) - 1; i >= 0; i-- {
		if diff[i] > 0 {
			mx = upper(i)
			break
		}
	}
	return map[string]any{"count": total, "p50_ms": q(0.5) * 1000,
		"p99_ms": q(0.99) * 1000, "max_ms": mx * 1000}
}

func rtStats() map[string]any {
	rtMu.Lock()
	base := rtBase
	rtMu.Unlock()
	if base == nil {
		return map[string]any{"ok": false, "error": "rt_reset first"}
	}
	now := readRT()
	d := func(n string) float64 {
		a, okA := base.vals[n]
		b, okB := now.vals[n]
		if !okA || !okB {
			return math.NaN()
		}
		return scalar(b) - scalar(a)
	}
	reqs := now.reqs - base.reqs
	out := map[string]any{"ok": true, "requests": reqs,
		"elapsed_s": now.t.Sub(base.t).Seconds(), "gomaxprocs": runtime.GOMAXPROCS(0),
		"gogc": currentGOGC}
	perReq := func(x float64) any {
		if reqs == 0 || math.IsNaN(x) {
			return nil
		}
		return x / float64(reqs)
	}
	out["gc_cycles"] = d("/gc/cycles/total:gc-cycles")
	out["alloc_bytes_per_req"] = perReq(d("/gc/heap/allocs:bytes"))
	out["alloc_objects_per_req"] = perReq(d("/gc/heap/allocs:objects"))
	gc, user, idle, tot := d("/cpu/classes/gc/total:cpu-seconds"),
		d("/cpu/classes/user:cpu-seconds"), d("/cpu/classes/idle:cpu-seconds"),
		d("/cpu/classes/total:cpu-seconds")
	out["cpu_s"] = map[string]any{"gc": gc, "user": user, "idle": idle, "total": tot}
	if tot > 0 {
		out["gc_cpu_fraction"] = gc / tot
		out["busy_fraction"] = (tot - idle) / tot
	}
	for _, n := range []string{"/sched/pauses/total/gc:seconds", "/gc/pauses:seconds"} {
		if a, ok := base.vals[n]; ok {
			out["gc_pauses"] = histDiff(a, now.vals[n])
			break
		}
	}
	if a, ok := base.vals["/sched/latencies:seconds"]; ok {
		out["sched_latency"] = histDiff(a, now.vals["/sched/latencies:seconds"])
	}
	return out
}

var currentGOGC = 100

func setGC(req map[string]any) map[string]any {
	if v, ok := req["gogc"].(float64); ok {
		currentGOGC = int(v)
		debug.SetGCPercent(int(v)) // -1 turns GC off
	}
	limit := int64(math.MaxInt64)
	if v, ok := req["mem_limit_mib"].(float64); ok && v > 0 {
		limit = int64(v) << 20
	}
	debug.SetMemoryLimit(limit)
	runtime.GC()
	return map[string]any{"ok": true, "gogc": currentGOGC, "mem_limit_bytes": limit}
}

// ---------------------------------------------------------------- serving ---

func serve(conn io.ReadWriteCloser) {
	defer conn.Close()
	r := bufio.NewReader(conn)
	for {
		req, frameUs, err := recvFrame(r)
		if err != nil {
			return
		}
		op, _ := req["op"].(string)
		var resp map[string]any
		switch op {
		case "rt_reset":
			rtMu.Lock()
			rtBase = readRT()
			rtMu.Unlock()
			resp = map[string]any{"ok": true}
		case "rt_stats":
			resp = rtStats()
		case "set_gc":
			resp = setGC(req)
		case "boot_info":
			full, _ := req["full_kmsg"].(bool)
			resp = bootInfo(full)
		case "init":
			t0 := time.Now()
			wrapped, _ := req["wrapped_key"].(string)
			creds, _ := req["creds"].(map[string]any)
			key, err := kmsDecrypt(wrapped, creds)
			if err != nil {
				resp = map[string]any{"ok": false, "error": err.Error()}
				break
			}
			mu.Lock()
			dataKey = key
			mu.Unlock()
			ms := float64(time.Since(t0).Microseconds()) / 1000
			resp = map[string]any{"ok": true, "kms_unwrap_ms": ms}
			logf("data key unwrapped in %.1f ms", ms)
		default:
			mu.Lock()
			ready := dataKey != nil
			mu.Unlock()
			switch {
			case !ready:
				resp = map[string]any{"ok": false, "error": "not initialized"}
			default:
				t0 := time.Now()
				mu.Lock()
				key := dataKey
				mu.Unlock()
				resp = handle(key, req)
				resp["service_us"] = us(time.Since(t0))
				if st, ok := resp["stages_us"].(map[string]any); ok {
					st["frame_decode_us"] = frameUs
				}
			}
		}
		if err := sendFrame(conn, resp); err != nil {
			return
		}
	}
}

// AF_VSOCK without x/sys: sockaddr_vm is {u16 family, u16 reserved, u32 port,
// u32 cid, u8 zero[4]}.
type sockaddrVM struct {
	family   uint16
	reserved uint16
	port     uint32
	cid      uint32
	zero     [4]byte
}

func listenVsock(p uint32) (int, error) {
	fd, err := syscall.Socket(afVsock, syscall.SOCK_STREAM|syscall.SOCK_CLOEXEC, 0)
	if err != nil {
		return -1, fmt.Errorf("socket: %w", err)
	}
	sa := sockaddrVM{family: afVsock, port: p, cid: vmaddrCIDAny}
	if _, _, e := syscall.Syscall(syscall.SYS_BIND, uintptr(fd),
		uintptr(unsafe.Pointer(&sa)), unsafe.Sizeof(sa)); e != 0 {
		syscall.Close(fd)
		return -1, fmt.Errorf("bind: %w", e)
	}
	if err := syscall.Listen(fd, 128); err != nil {
		syscall.Close(fd)
		return -1, fmt.Errorf("listen: %w", err)
	}
	return fd, nil
}

func acceptVsock(fd int) (*os.File, error) {
	for {
		nfd, _, e := syscall.Syscall6(syscall.SYS_ACCEPT4, uintptr(fd), 0, 0,
			syscall.SOCK_CLOEXEC, 0, 0)
		if e == syscall.EINTR {
			continue
		}
		if e != 0 {
			return nil, e
		}
		return os.NewFile(nfd, "vsock-conn"), nil
	}
}

func main() {
	tMain = bootTime()
	logf("starting, pid=%d transport=%s", os.Getpid(), transport)
	p, err := strconv.ParseUint(port, 10, 32)
	if err != nil {
		logf("bad ENCLAVE_PORT %q", port)
		os.Exit(2)
	}
	tSetup = bootTime()

	if transport == "tcp" { // laptop / CI only
		ln, err := net.Listen("tcp", "127.0.0.1:"+port)
		if err != nil {
			logf("listen: %v", err)
			os.Exit(1)
		}
		tListen = bootTime()
		logf("listening on tcp (dev)")
		for {
			c, err := ln.Accept()
			if err != nil {
				continue
			}
			if tc, ok := c.(*net.TCPConn); ok {
				tc.SetNoDelay(true)
			}
			go serve(c)
		}
	}

	fd, err := listenVsock(uint32(p))
	if err != nil {
		logf("%v", err)
		os.Exit(1)
	}
	tListen = bootTime()
	logf("listening on vsock port %d", p)
	for {
		c, err := acceptVsock(fd)
		if err != nil {
			if errors.Is(err, syscall.EMFILE) {
				time.Sleep(10 * time.Millisecond)
			}
			continue
		}
		go serve(c)
	}
}
