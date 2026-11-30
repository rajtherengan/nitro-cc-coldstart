# Steady state, 20 runs (vsock)

Boundary: enclave + vsock transport; 2 clients. Latency: 1000 requests per size after 100 warm-up. Batch: 0 requests of 1000 records timed from launch. Means over runs with 95% t-intervals. 'ready' = time from launch to key unwrapped (vsock).

## Per-request latency

| config | records | p50 ms | p99 ms | req/s | service p50 ms |
|---|---|---|---|---|---|
| app m1024 | 1000 | 2.154 [2.080, 2.228] | 5.25 [3.02, 7.48] | 889 [833, 944] | 0.895 [0.890, 0.900] |
| app_slim m1024 | 1000 | 1.775 [1.757, 1.794] | 6.10 [4.83, 7.36] | 960 [895, 1026] | 0.828 [0.826, 0.829] |

## Stage times at 1000 records (us)

| config | frame_decode | b64 | decrypt | records_decode | aggregate |
|---|---|---|---|---|---|
| app m1024 | 83 [77, 88] | 82 [82, 82] | 32 [31, 33] | 628 [625, 631] | 110 [109, 111] |
| app_slim m1024 | 340 [338, 342] | 64 [64, 64] | 18 [18, 18] | 741 [740, 742] | 3 [3, 3] |

## Go runtime over the measured window at 1000 records

| config | GC cycles | GC pause p99 ms | GC pause max ms | sched p99 ms | sched max ms | KB alloc/req | objects/req | GC CPU share | busy share |
|---|---|---|---|---|---|---|---|---|---|
| app_slim m1024 | 85 [84, 85] | 0.20 [0.19, 0.21] | 0.21 [0.20, 0.22] | 0.11 [0.10, 0.13] | 0.18 [0.15, 0.20] | 285 [285, 285] | 581 [580, 581] | 0.008 [0.007, 0.008] | 0.338 [0.336, 0.341] |

CPU shares come from the Go runtime's estimates, which update at GC cycles; with GC off they are not meaningful.

## Paired differences (slim minus Python, same round, same memory)

| slim config | memory | records | p50 ms | p99 ms | req/s |
|---|---|---|---|---|---|
| app_slim | 1024 | 1000 | -0.379 [-0.454, -0.304] | +0.84 [-1.59, +3.28] | +72 [-8, +152] |
