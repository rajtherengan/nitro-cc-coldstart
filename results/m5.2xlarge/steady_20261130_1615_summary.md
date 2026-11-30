# Steady state, 20 runs (vsock)

Boundary: enclave + vsock transport; 8 clients. Latency: 1000 requests per size after 100 warm-up. Batch: 0 requests of 1000 records timed from launch. Means over runs with 95% t-intervals. 'ready' = time from launch to key unwrapped (vsock).

## Per-request latency

| config | records | p50 ms | p99 ms | req/s | service p50 ms |
|---|---|---|---|---|---|
| app m1024 | 1000 | 8.055 [8.022, 8.088] | 20.80 [20.48, 21.11] | 878 [876, 881] | 0.906 [0.903, 0.909] |
| app_slim m1024 | 1000 | 3.352 [2.907, 3.797] | 28.86 [26.22, 31.50] | 1339 [1309, 1368] | 1.680 [1.649, 1.711] |

## Stage times at 1000 records (us)

| config | frame_decode | b64 | decrypt | records_decode | aggregate |
|---|---|---|---|---|---|
| app m1024 | 89 [89, 89] | 84 [84, 84] | 35 [35, 35] | 630 [628, 633] | 112 [111, 112] |
| app_slim m1024 | 628 [612, 644] | 114 [113, 114] | 30 [30, 30] | 1494 [1471, 1517] | 5 [5, 5] |

## Go runtime over the measured window at 1000 records

| config | GC cycles | GC pause p99 ms | GC pause max ms | sched p99 ms | sched max ms | KB alloc/req | objects/req | GC CPU share | busy share |
|---|---|---|---|---|---|---|---|---|---|
| app_slim m1024 | 116 [114, 119] | 0.19 [0.17, 0.20] | 0.23 [0.20, 0.26] | 7.03 [6.66, 7.39] | 13.53 [11.02, 16.04] | 285 [285, 285] | 581 [580, 581] | 0.030 [0.029, 0.032] | 0.985 [0.978, 0.992] |

CPU shares come from the Go runtime's estimates, which update at GC cycles; with GC off they are not meaningful.

## Paired differences (slim minus Python, same round, same memory)

| slim config | memory | records | p50 ms | p99 ms | req/s |
|---|---|---|---|---|---|
| app_slim | 1024 | 1000 | -4.703 [-5.147, -4.259] | +8.06 [+5.46, +10.66] | +460 [+430, +491] |
