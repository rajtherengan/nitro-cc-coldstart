# Steady state, 20 runs (vsock)

Boundary: enclave + vsock transport; 16 clients. Latency: 1000 requests per size after 100 warm-up. Batch: 0 requests of 1000 records timed from launch. Means over runs with 95% t-intervals. 'ready' = time from launch to key unwrapped (vsock).

## Per-request latency

| config | records | p50 ms | p99 ms | req/s | service p50 ms |
|---|---|---|---|---|---|
| app m1024 | 1000 | 16.403 [16.159, 16.646] | 53.11 [51.90, 54.32] | 800 [798, 801] | 0.969 [0.967, 0.970] |
| app_slim m1024 | 1000 | 4.903 [3.350, 6.455] | 155.02 [144.04, 166.00] | 658 [654, 662] | 1.628 [1.615, 1.641] |

## Stage times at 1000 records (us)

| config | frame_decode | b64 | decrypt | records_decode | aggregate |
|---|---|---|---|---|---|
| app m1024 | 130 [130, 131] | 86 [85, 88] | 37 [36, 37] | 664 [662, 666] | 112 [112, 113] |
| app_slim m1024 | 632 [627, 636] | 115 [114, 115] | 30 [29, 30] | 1462 [1452, 1472] | 4 [4, 4] |

## Go runtime over the measured window at 1000 records

| config | GC cycles | GC pause p99 ms | GC pause max ms | sched p99 ms | sched max ms | KB alloc/req | objects/req | GC CPU share | busy share |
|---|---|---|---|---|---|---|---|---|---|
| app_slim m1024 | 127 [125, 130] | 0.71 [0.15, 1.26] | 1.44 [0.50, 2.39] | 45.30 [40.24, 50.35] | 73.82 [62.59, 85.05] | 285 [285, 285] | 581 [580, 581] | 0.028 [0.026, 0.031] | 0.996 [0.995, 0.997] |

CPU shares come from the Go runtime's estimates, which update at GC cycles; with GC off they are not meaningful.

## Paired differences (slim minus Python, same round, same memory)

| slim config | memory | records | p50 ms | p99 ms | req/s |
|---|---|---|---|---|---|
| app_slim | 1024 | 1000 | -11.500 [-13.069, -9.931] | +101.91 [+90.46, +113.36] | -142 [-147, -137] |
