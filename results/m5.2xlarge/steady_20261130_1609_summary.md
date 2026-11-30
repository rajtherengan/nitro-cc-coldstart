# Steady state, 20 runs (vsock)

Boundary: enclave + vsock transport; 1 clients. Latency: 1000 requests per size after 100 warm-up. Batch: 0 requests of 1000 records timed from launch. Means over runs with 95% t-intervals. 'ready' = time from launch to key unwrapped (vsock).

## Per-request latency

| config | records | p50 ms | p99 ms | req/s | service p50 ms |
|---|---|---|---|---|---|
| app m1024 | 1000 | 1.394 [1.375, 1.414] | 1.45 [1.43, 1.48] | 713 [704, 723] | 0.873 [0.870, 0.877] |
| app_slim m1024 | 1000 | 1.667 [1.653, 1.682] | 2.44 [2.36, 2.52] | 580 [577, 582] | 0.821 [0.820, 0.821] |

## Stage times at 1000 records (us)

| config | frame_decode | b64 | decrypt | records_decode | aggregate |
|---|---|---|---|---|---|
| app m1024 | 78 [75, 82] | 82 [81, 82] | 31 [30, 31] | 610 [609, 612] | 109 [109, 110] |
| app_slim m1024 | 335 [333, 336] | 63 [63, 63] | 18 [18, 18] | 735 [734, 736] | 3 [3, 3] |

## Go runtime over the measured window at 1000 records

| config | GC cycles | GC pause p99 ms | GC pause max ms | sched p99 ms | sched max ms | KB alloc/req | objects/req | GC CPU share | busy share |
|---|---|---|---|---|---|---|---|---|---|
| app_slim m1024 | 92 [91, 94] | 0.20 [0.20, 0.20] | 0.20 [0.20, 0.20] | 0.07 [0.05, 0.08] | 0.12 [0.12, 0.13] | 285 [285, 285] | 580 [580, 581] | 0.004 [0.004, 0.005] | 0.258 [0.257, 0.258] |

CPU shares come from the Go runtime's estimates, which update at GC cycles; with GC off they are not meaningful.

## Paired differences (slim minus Python, same round, same memory)

| slim config | memory | records | p50 ms | p99 ms | req/s |
|---|---|---|---|---|---|
| app_slim | 1024 | 1000 | +0.273 [+0.252, +0.294] | +0.99 [+0.90, +1.09] | -133 [-142, -125] |
