# Steady state, 20 runs (vsock)

Boundary: enclave + vsock transport; 1 clients. Latency: 1000 requests per size after 100 warm-up. Batch: 0 requests of 1000 records timed from launch. Means over runs with 95% t-intervals. 'ready' = time from launch to key unwrapped (vsock).

## Per-request latency

| config | records | p50 ms | p99 ms | req/s | service p50 ms |
|---|---|---|---|---|---|
| app m1024 | 1000 | 1.399 [1.396, 1.403] | 2.59 [1.11, 4.07] | 692 [667, 717] | 0.866 [0.856, 0.876] |
| app_slim m1024 | 1000 | 1.578 [1.577, 1.580] | 2.39 [1.81, 2.98] | 616 [611, 621] | 0.816 [0.815, 0.816] |

## Stage times at 1000 records (us)

| config | frame_decode | b64 | decrypt | records_decode | aggregate |
|---|---|---|---|---|---|
| app m1024 | 79 [75, 83] | 81 [80, 82] | 31 [30, 31] | 606 [598, 614] | 108 [107, 110] |
| app_slim m1024 | 331 [331, 331] | 63 [63, 63] | 18 [18, 18] | 730 [730, 731] | 3 [3, 3] |

## Go runtime over the measured window at 1000 records

| config | GC cycles | GC pause p99 ms | GC pause max ms | sched p99 ms | sched max ms | KB alloc/req | objects/req | GC CPU share | busy share |
|---|---|---|---|---|---|---|---|---|---|
| app_slim m1024 | 81 [80, 82] | 0.20 [0.20, 0.20] | 0.20 [0.20, 0.20] | 0.09 [0.07, 0.11] | 0.17 [0.15, 0.19] | 285 [285, 285] | 581 [580, 581] | 0.003 [0.003, 0.003] | 0.172 [0.172, 0.173] |

CPU shares come from the Go runtime's estimates, which update at GC cycles; with GC off they are not meaningful.

## Paired differences (slim minus Python, same round, same memory)

| slim config | memory | records | p50 ms | p99 ms | req/s |
|---|---|---|---|---|---|
| app_slim | 1024 | 1000 | +0.179 [+0.176, +0.182] | -0.20 [-1.85, +1.46] | -76 [-102, -50] |
