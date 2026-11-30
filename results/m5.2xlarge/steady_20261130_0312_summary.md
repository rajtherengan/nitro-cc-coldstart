# Steady state, 30 runs (vsock)

Boundary: enclave + vsock transport; 8 clients. Latency: 1000 requests per size after 100 warm-up. Batch: 0 requests of 1000 records timed from launch. Means over runs with 95% t-intervals. 'ready' = time from launch to key unwrapped (vsock).

## Per-request latency

| config | records | p50 ms | p99 ms | req/s | service p50 ms |
|---|---|---|---|---|---|
| app_slim[gogc=100] m1024 | 1000 | 6.394 [5.191, 7.598] | 78.02 [74.45, 81.58] | 575 [568, 582] | 1.811 [1.787, 1.834] |
| app_slim[gogc=400] m1024 | 1000 | 8.180 [7.051, 9.309] | 64.21 [58.90, 69.52] | 594 [588, 600] | 1.793 [1.780, 1.806] |
| app_slim[gogc=off] m1024 | 1000 | 10.275 [9.218, 11.333] | 67.14 [61.58, 72.69] | 507 [504, 511] | 2.117 [2.106, 2.129] |

## Stage times at 1000 records (us)

| config | frame_decode | b64 | decrypt | records_decode | aggregate |
|---|---|---|---|---|---|
| app_slim[gogc=100] m1024 | 700 [685, 715] | 122 [122, 122] | 31 [31, 32] | 1620 [1607, 1632] | 5 [5, 5] |
| app_slim[gogc=400] m1024 | 728 [718, 739] | 125 [125, 125] | 33 [33, 33] | 1606 [1597, 1614] | 5 [5, 5] |
| app_slim[gogc=off] m1024 | 883 [874, 892] | 208 [207, 210] | 113 [113, 114] | 1731 [1724, 1737] | 5 [5, 5] |

## Go runtime over the measured window at 1000 records

| config | GC cycles | GC pause p99 ms | GC pause max ms | sched p99 ms | sched max ms | KB alloc/req | objects/req | GC CPU share | busy share |
|---|---|---|---|---|---|---|---|---|---|
| app_slim[gogc=100] m1024 | 105 [103, 107] | 0.20 [0.18, 0.22] | 1.10 [0.14, 2.07] | 29.78 [26.80, 32.76] | 52.85 [47.16, 58.54] | 285 [285, 285] | 581 [580, 581] | 0.022 [0.020, 0.024] | 0.994 [0.991, 0.998] |
| app_slim[gogc=400] m1024 | 20 [19, 20] | 0.34 [0.03, 0.65] | 0.34 [0.03, 0.65] | 46.14 [39.66, 52.61] | 68.79 [60.40, 77.17] | 285 [285, 285] | 581 [580, 581] | 0.005 [0.004, 0.006] | 0.996 [0.994, 0.998] |
| app_slim[gogc=off] m1024 | 0 [0, 0] | 0.00 [0.00, 0.00] | 0.00 [0.00, 0.00] | 49.91 [41.38, 58.44] | 72.98 [62.02, 83.94] | 285 [285, 285] | 580 [580, 580] | -- | -- |

CPU shares come from the Go runtime's estimates, which update at GC cycles; with GC off they are not meaningful.
