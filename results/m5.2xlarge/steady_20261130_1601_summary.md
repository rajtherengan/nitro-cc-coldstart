# Steady state, 20 runs (vsock)

Boundary: enclave + vsock transport; 2 clients. Latency: 1000 requests per size after 100 warm-up. Batch: 0 requests of 1000 records timed from launch. Means over runs with 95% t-intervals. 'ready' = time from launch to key unwrapped (vsock).

## Per-request latency

| config | records | p50 ms | p99 ms | req/s | service p50 ms |
|---|---|---|---|---|---|
| app m1024 | 1000 | 2.447 [2.442, 2.452] | 2.52 [2.52, 2.53] | 815 [813, 816] | 0.986 [0.985, 0.988] |
| app_slim m1024 | 1000 | 2.877 [2.864, 2.889] | 6.26 [5.92, 6.60] | 648 [643, 653] | 1.613 [1.603, 1.622] |

## Stage times at 1000 records (us)

| config | frame_decode | b64 | decrypt | records_decode | aggregate |
|---|---|---|---|---|---|
| app m1024 | 93 [92, 94] | 83 [83, 83] | 35 [35, 35] | 707 [706, 709] | 112 [112, 113] |
| app_slim m1024 | 683 [663, 703] | 120 [116, 124] | 30 [29, 30] | 1444 [1437, 1451] | 4 [4, 4] |

## Go runtime over the measured window at 1000 records

| config | GC cycles | GC pause p99 ms | GC pause max ms | sched p99 ms | sched max ms | KB alloc/req | objects/req | GC CPU share | busy share |
|---|---|---|---|---|---|---|---|---|---|
| app_slim m1024 | 87 [85, 88] | 0.13 [0.10, 0.17] | 0.18 [0.14, 0.21] | 3.28 [2.27, 4.28] | 17.62 [11.37, 23.86] | 285 [285, 285] | 580 [580, 581] | 0.018 [0.016, 0.020] | 0.919 [0.908, 0.930] |

CPU shares come from the Go runtime's estimates, which update at GC cycles; with GC off they are not meaningful.

## Paired differences (slim minus Python, same round, same memory)

| slim config | memory | records | p50 ms | p99 ms | req/s |
|---|---|---|---|---|---|
| app_slim | 1024 | 1000 | +0.430 [+0.415, +0.445] | +3.74 [+3.40, +4.08] | -166 [-171, -161] |
