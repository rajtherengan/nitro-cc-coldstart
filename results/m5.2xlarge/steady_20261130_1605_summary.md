# Steady state, 20 runs (vsock)

Boundary: enclave + vsock transport; 8 clients. Latency: 1000 requests per size after 100 warm-up. Batch: 0 requests of 1000 records timed from launch. Means over runs with 95% t-intervals. 'ready' = time from launch to key unwrapped (vsock).

## Per-request latency

| config | records | p50 ms | p99 ms | req/s | service p50 ms |
|---|---|---|---|---|---|
| app m1024 | 1000 | 8.814 [8.608, 9.019] | 21.35 [20.87, 21.84] | 812 [811, 814] | 0.959 [0.957, 0.961] |
| app_slim m1024 | 1000 | 3.810 [2.998, 4.622] | 75.82 [70.22, 81.41] | 676 [670, 682] | 1.606 [1.596, 1.616] |

## Stage times at 1000 records (us)

| config | frame_decode | b64 | decrypt | records_decode | aggregate |
|---|---|---|---|---|---|
| app m1024 | 127 [127, 128] | 85 [84, 85] | 36 [36, 36] | 666 [664, 668] | 112 [112, 113] |
| app_slim m1024 | 632 [626, 637] | 115 [114, 115] | 29 [29, 30] | 1445 [1436, 1455] | 4 [4, 4] |

## Go runtime over the measured window at 1000 records

| config | GC cycles | GC pause p99 ms | GC pause max ms | sched p99 ms | sched max ms | KB alloc/req | objects/req | GC CPU share | busy share |
|---|---|---|---|---|---|---|---|---|---|
| app_slim m1024 | 107 [105, 108] | 0.22 [0.02, 0.43] | 1.34 [0.50, 2.18] | 25.59 [23.37, 27.80] | 46.98 [38.40, 55.55] | 285 [285, 285] | 581 [580, 581] | 0.021 [0.019, 0.023] | 0.992 [0.989, 0.996] |

CPU shares come from the Go runtime's estimates, which update at GC cycles; with GC off they are not meaningful.

## Paired differences (slim minus Python, same round, same memory)

| slim config | memory | records | p50 ms | p99 ms | req/s |
|---|---|---|---|---|---|
| app_slim | 1024 | 1000 | -5.004 [-5.879, -4.129] | +54.46 [+49.09, +59.84] | -137 [-142, -131] |
