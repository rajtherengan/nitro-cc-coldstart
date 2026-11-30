# Steady state, 20 runs (vsock)

Boundary: enclave + vsock transport; 16 clients. Latency: 1000 requests per size after 100 warm-up. Batch: 0 requests of 1000 records timed from launch. Means over runs with 95% t-intervals. 'ready' = time from launch to key unwrapped (vsock).

## Per-request latency

| config | records | p50 ms | p99 ms | req/s | service p50 ms |
|---|---|---|---|---|---|
| app m1024 | 1000 | 15.535 [15.278, 15.793] | 48.87 [47.74, 50.00] | 872 [861, 884] | 0.931 [0.920, 0.941] |
| app_slim m1024 | 1000 | 7.892 [7.562, 8.223] | 37.28 [35.13, 39.44] | 1452 [1415, 1489] | 2.150 [2.109, 2.192] |

## Stage times at 1000 records (us)

| config | frame_decode | b64 | decrypt | records_decode | aggregate |
|---|---|---|---|---|---|
| app m1024 | 86 [85, 87] | 85 [85, 86] | 35 [35, 36] | 649 [641, 656] | 114 [113, 116] |
| app_slim m1024 | 800 [783, 816] | 117 [116, 119] | 32 [31, 32] | 1861 [1822, 1900] | 5 [5, 5] |

## Go runtime over the measured window at 1000 records

| config | GC cycles | GC pause p99 ms | GC pause max ms | sched p99 ms | sched max ms | KB alloc/req | objects/req | GC CPU share | busy share |
|---|---|---|---|---|---|---|---|---|---|
| app_slim m1024 | 161 [157, 166] | 0.23 [0.22, 0.23] | 0.32 [0.23, 0.42] | 3.36 [3.16, 3.55] | 9.96 [8.89, 11.04] | 285 [285, 285] | 584 [583, 584] | 0.053 [0.050, 0.056] | 0.944 [0.936, 0.951] |

CPU shares come from the Go runtime's estimates, which update at GC cycles; with GC off they are not meaningful.

## Paired differences (slim minus Python, same round, same memory)

| slim config | memory | records | p50 ms | p99 ms | req/s |
|---|---|---|---|---|---|
| app_slim | 1024 | 1000 | -7.643 [-8.164, -7.122] | -11.59 [-13.61, -9.57] | +580 [+541, +619] |
