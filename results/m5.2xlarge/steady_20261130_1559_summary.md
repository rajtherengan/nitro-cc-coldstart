# Steady state, 20 runs (vsock)

Boundary: enclave + vsock transport; 1 clients. Latency: 1000 requests per size after 100 warm-up. Batch: 0 requests of 1000 records timed from launch. Means over runs with 95% t-intervals. 'ready' = time from launch to key unwrapped (vsock).

## Per-request latency

| config | records | p50 ms | p99 ms | req/s | service p50 ms |
|---|---|---|---|---|---|
| app m1024 | 1000 | 1.470 [1.467, 1.473] | 1.51 [1.51, 1.52] | 678 [676, 679] | 0.882 [0.879, 0.885] |
| app_slim m1024 | 1000 | 1.676 [1.670, 1.681] | 2.63 [2.62, 2.64] | 567 [565, 568] | 0.822 [0.821, 0.824] |

## Stage times at 1000 records (us)

| config | frame_decode | b64 | decrypt | records_decode | aggregate |
|---|---|---|---|---|---|
| app m1024 | 92 [92, 92] | 82 [82, 82] | 33 [33, 33] | 613 [611, 616] | 110 [110, 110] |
| app_slim m1024 | 346 [346, 346] | 64 [63, 64] | 18 [18, 18] | 736 [734, 737] | 3 [3, 3] |

## Go runtime over the measured window at 1000 records

| config | GC cycles | GC pause p99 ms | GC pause max ms | sched p99 ms | sched max ms | KB alloc/req | objects/req | GC CPU share | busy share |
|---|---|---|---|---|---|---|---|---|---|
| app_slim m1024 | 81 [80, 81] | 0.03 [0.02, 0.03] | 0.04 [0.03, 0.04] | 0.07 [0.07, 0.08] | 0.65 [0.20, 1.11] | 285 [285, 285] | 580 [580, 581] | 0.007 [0.006, 0.007] | 0.518 [0.517, 0.520] |

CPU shares come from the Go runtime's estimates, which update at GC cycles; with GC off they are not meaningful.

## Paired differences (slim minus Python, same round, same memory)

| slim config | memory | records | p50 ms | p99 ms | req/s |
|---|---|---|---|---|---|
| app_slim | 1024 | 1000 | +0.206 [+0.199, +0.213] | +1.12 [+1.10, +1.13] | -111 [-113, -108] |
