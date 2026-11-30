# Steady state, 20 runs (vsock)

Boundary: enclave + vsock transport; 4 clients. Latency: 1000 requests per size after 100 warm-up. Batch: 0 requests of 1000 records timed from launch. Means over runs with 95% t-intervals. 'ready' = time from launch to key unwrapped (vsock).

## Per-request latency

| config | records | p50 ms | p99 ms | req/s | service p50 ms |
|---|---|---|---|---|---|
| app m1024 | 1000 | 4.883 [4.874, 4.892] | 9.56 [9.24, 9.87] | 811 [808, 813] | 0.966 [0.963, 0.969] |
| app_slim m1024 | 1000 | 3.814 [3.154, 4.474] | 29.81 [27.31, 32.32] | 671 [663, 679] | 1.612 [1.598, 1.626] |

## Stage times at 1000 records (us)

| config | frame_decode | b64 | decrypt | records_decode | aggregate |
|---|---|---|---|---|---|
| app m1024 | 125 [124, 126] | 85 [84, 85] | 36 [36, 36] | 667 [665, 670] | 112 [112, 112] |
| app_slim m1024 | 640 [628, 652] | 115 [114, 115] | 29 [29, 30] | 1451 [1439, 1462] | 4 [4, 4] |

## Go runtime over the measured window at 1000 records

| config | GC cycles | GC pause p99 ms | GC pause max ms | sched p99 ms | sched max ms | KB alloc/req | objects/req | GC CPU share | busy share |
|---|---|---|---|---|---|---|---|---|---|
| app_slim m1024 | 98 [97, 100] | 0.19 [0.15, 0.24] | 0.65 [0.28, 1.02] | 14.68 [13.27, 16.09] | 24.75 [19.37, 30.12] | 285 [285, 285] | 581 [580, 581] | 0.018 [0.016, 0.020] | 0.993 [0.989, 0.996] |

CPU shares come from the Go runtime's estimates, which update at GC cycles; with GC off they are not meaningful.

## Paired differences (slim minus Python, same round, same memory)

| slim config | memory | records | p50 ms | p99 ms | req/s |
|---|---|---|---|---|---|
| app_slim | 1024 | 1000 | -1.069 [-1.734, -0.404] | +20.26 [+18.05, +22.47] | -140 [-149, -131] |
