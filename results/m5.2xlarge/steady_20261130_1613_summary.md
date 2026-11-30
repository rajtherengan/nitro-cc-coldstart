# Steady state, 20 runs (vsock)

Boundary: enclave + vsock transport; 4 clients. Latency: 1000 requests per size after 100 warm-up. Batch: 0 requests of 1000 records timed from launch. Means over runs with 95% t-intervals. 'ready' = time from launch to key unwrapped (vsock).

## Per-request latency

| config | records | p50 ms | p99 ms | req/s | service p50 ms |
|---|---|---|---|---|---|
| app m1024 | 1000 | 4.542 [4.520, 4.564] | 8.91 [8.71, 9.11] | 871 [867, 874] | 0.906 [0.904, 0.908] |
| app_slim m1024 | 1000 | 2.891 [2.838, 2.945] | 5.22 [4.70, 5.75] | 1339 [1293, 1385] | 1.613 [1.594, 1.632] |

## Stage times at 1000 records (us)

| config | frame_decode | b64 | decrypt | records_decode | aggregate |
|---|---|---|---|---|---|
| app m1024 | 90 [90, 90] | 84 [84, 84] | 35 [35, 35] | 630 [628, 632] | 112 [111, 112] |
| app_slim m1024 | 623 [610, 636] | 112 [112, 113] | 30 [29, 30] | 1448 [1433, 1462] | 4 [4, 4] |

## Go runtime over the measured window at 1000 records

| config | GC cycles | GC pause p99 ms | GC pause max ms | sched p99 ms | sched max ms | KB alloc/req | objects/req | GC CPU share | busy share |
|---|---|---|---|---|---|---|---|---|---|
| app_slim m1024 | 101 [100, 102] | 0.20 [0.20, 0.20] | 0.22 [0.20, 0.24] | 2.67 [1.26, 4.09] | 7.08 [5.92, 8.24] | 285 [285, 285] | 581 [580, 581] | 0.022 [0.022, 0.023] | 0.954 [0.933, 0.976] |

CPU shares come from the Go runtime's estimates, which update at GC cycles; with GC off they are not meaningful.

## Paired differences (slim minus Python, same round, same memory)

| slim config | memory | records | p50 ms | p99 ms | req/s |
|---|---|---|---|---|---|
| app_slim | 1024 | 1000 | -1.651 [-1.710, -1.591] | -3.69 [-4.22, -3.16] | +468 [+423, +513] |
