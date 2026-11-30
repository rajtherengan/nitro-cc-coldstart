# Steady state, 20 runs (vsock)

Boundary: enclave + vsock transport; 2 clients. Latency: 1000 requests per size after 100 warm-up. Batch: 0 requests of 1000 records timed from launch. Means over runs with 95% t-intervals. 'ready' = time from launch to key unwrapped (vsock).

## Per-request latency

| config | records | p50 ms | p99 ms | req/s | service p50 ms |
|---|---|---|---|---|---|
| app m1024 | 1000 | 2.240 [2.208, 2.273] | 2.29 [2.25, 2.32] | 892 [879, 904] | 0.927 [0.910, 0.945] |
| app_slim m1024 | 1000 | 1.828 [1.815, 1.841] | 2.97 [2.93, 3.02] | 1001 [987, 1014] | 0.861 [0.842, 0.880] |

## Stage times at 1000 records (us)

| config | frame_decode | b64 | decrypt | records_decode | aggregate |
|---|---|---|---|---|---|
| app m1024 | 93 [87, 98] | 83 [83, 83] | 34 [34, 34] | 648 [636, 660] | 111 [111, 111] |
| app_slim m1024 | 382 [374, 390] | 64 [64, 64] | 19 [18, 19] | 755 [750, 760] | 3 [3, 3] |

## Go runtime over the measured window at 1000 records

| config | GC cycles | GC pause p99 ms | GC pause max ms | sched p99 ms | sched max ms | KB alloc/req | objects/req | GC CPU share | busy share |
|---|---|---|---|---|---|---|---|---|---|
| app_slim m1024 | 86 [85, 87] | 0.20 [0.20, 0.20] | 0.20 [0.20, 0.20] | 0.08 [0.08, 0.08] | 0.29 [0.03, 0.55] | 285 [285, 285] | 581 [581, 581] | 0.010 [0.010, 0.010] | 0.511 [0.510, 0.512] |

CPU shares come from the Go runtime's estimates, which update at GC cycles; with GC off they are not meaningful.

## Paired differences (slim minus Python, same round, same memory)

| slim config | memory | records | p50 ms | p99 ms | req/s |
|---|---|---|---|---|---|
| app_slim | 1024 | 1000 | -0.412 [-0.447, -0.378] | +0.69 [+0.62, +0.76] | +109 [+90, +127] |
