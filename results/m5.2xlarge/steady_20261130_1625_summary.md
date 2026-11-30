# Steady state, 20 runs (vsock)

Boundary: enclave + vsock transport; 8 clients. Latency: 1000 requests per size after 100 warm-up. Batch: 0 requests of 1000 records timed from launch. Means over runs with 95% t-intervals. 'ready' = time from launch to key unwrapped (vsock).

## Per-request latency

| config | records | p50 ms | p99 ms | req/s | service p50 ms |
|---|---|---|---|---|---|
| app m1024 | 1000 | 8.032 [7.970, 8.094] | 21.26 [20.91, 21.60] | 884 [881, 887] | 0.906 [0.903, 0.908] |
| app_slim m1024 | 1000 | 4.421 [4.305, 4.537] | 15.52 [14.63, 16.41] | 1418 [1387, 1448] | 1.723 [1.681, 1.766] |

## Stage times at 1000 records (us)

| config | frame_decode | b64 | decrypt | records_decode | aggregate |
|---|---|---|---|---|---|
| app m1024 | 85 [84, 85] | 84 [84, 84] | 35 [35, 35] | 631 [629, 633] | 112 [111, 112] |
| app_slim m1024 | 631 [619, 642] | 113 [112, 113] | 30 [29, 30] | 1527 [1502, 1553] | 5 [5, 5] |

## Go runtime over the measured window at 1000 records

| config | GC cycles | GC pause p99 ms | GC pause max ms | sched p99 ms | sched max ms | KB alloc/req | objects/req | GC CPU share | busy share |
|---|---|---|---|---|---|---|---|---|---|
| app_slim m1024 | 140 [137, 143] | 0.23 [0.21, 0.24] | 0.26 [0.23, 0.28] | 3.30 [2.91, 3.70] | 9.65 [8.16, 11.14] | 285 [285, 285] | 582 [582, 583] | 0.036 [0.034, 0.038] | 0.924 [0.916, 0.931] |

CPU shares come from the Go runtime's estimates, which update at GC cycles; with GC off they are not meaningful.

## Paired differences (slim minus Python, same round, same memory)

| slim config | memory | records | p50 ms | p99 ms | req/s |
|---|---|---|---|---|---|
| app_slim | 1024 | 1000 | -3.611 [-3.733, -3.488] | -5.73 [-6.73, -4.74] | +534 [+504, +563] |
