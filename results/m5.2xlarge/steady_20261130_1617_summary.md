# Steady state, 20 runs (vsock)

Boundary: enclave + vsock transport; 16 clients. Latency: 1000 requests per size after 100 warm-up. Batch: 0 requests of 1000 records timed from launch. Means over runs with 95% t-intervals. 'ready' = time from launch to key unwrapped (vsock).

## Per-request latency

| config | records | p50 ms | p99 ms | req/s | service p50 ms |
|---|---|---|---|---|---|
| app m1024 | 1000 | 15.658 [15.448, 15.868] | 47.34 [45.65, 49.03] | 878 [875, 882] | 0.909 [0.907, 0.910] |
| app_slim m1024 | 1000 | 3.847 [3.338, 4.355] | 81.64 [76.19, 87.08] | 1287 [1266, 1308] | 1.762 [1.727, 1.796] |

## Stage times at 1000 records (us)

| config | frame_decode | b64 | decrypt | records_decode | aggregate |
|---|---|---|---|---|---|
| app m1024 | 87 [87, 88] | 84 [84, 84] | 35 [35, 35] | 632 [631, 634] | 112 [112, 112] |
| app_slim m1024 | 632 [618, 645] | 114 [114, 114] | 30 [30, 30] | 1548 [1524, 1573] | 5 [5, 5] |

## Go runtime over the measured window at 1000 records

| config | GC cycles | GC pause p99 ms | GC pause max ms | sched p99 ms | sched max ms | KB alloc/req | objects/req | GC CPU share | busy share |
|---|---|---|---|---|---|---|---|---|---|
| app_slim m1024 | 148 [146, 150] | 0.20 [0.20, 0.20] | 0.22 [0.20, 0.24] | 7.13 [6.08, 8.18] | 17.62 [14.36, 20.87] | 285 [285, 285] | 581 [581, 582] | 0.043 [0.042, 0.045] | 0.987 [0.984, 0.990] |

CPU shares come from the Go runtime's estimates, which update at GC cycles; with GC off they are not meaningful.

## Paired differences (slim minus Python, same round, same memory)

| slim config | memory | records | p50 ms | p99 ms | req/s |
|---|---|---|---|---|---|
| app_slim | 1024 | 1000 | -11.811 [-12.299, -11.324] | +34.29 [+27.91, +40.67] | +409 [+386, +431] |
