# Steady state, 20 runs (vsock)

Boundary: enclave + vsock transport; 4 clients. Latency: 1000 requests per size after 100 warm-up. Batch: 0 requests of 1000 records timed from launch. Means over runs with 95% t-intervals. 'ready' = time from launch to key unwrapped (vsock).

## Per-request latency

| config | records | p50 ms | p99 ms | req/s | service p50 ms |
|---|---|---|---|---|---|
| app m1024 | 1000 | 4.492 [4.478, 4.505] | 10.73 [10.33, 11.13] | 846 [840, 853] | 0.905 [0.903, 0.908] |
| app_slim m1024 | 1000 | 2.580 [2.520, 2.641] | 8.99 [8.90, 9.07] | 1173 [1129, 1218] | 1.174 [1.164, 1.184] |

## Stage times at 1000 records (us)

| config | frame_decode | b64 | decrypt | records_decode | aggregate |
|---|---|---|---|---|---|
| app m1024 | 85 [85, 86] | 83 [83, 84] | 35 [35, 35] | 630 [628, 632] | 112 [111, 112] |
| app_slim m1024 | 445 [437, 452] | 68 [66, 71] | 20 [20, 20] | 1037 [1027, 1047] | 4 [4, 4] |

## Go runtime over the measured window at 1000 records

| config | GC cycles | GC pause p99 ms | GC pause max ms | sched p99 ms | sched max ms | KB alloc/req | objects/req | GC CPU share | busy share |
|---|---|---|---|---|---|---|---|---|---|
| app_slim m1024 | 102 [101, 103] | 0.21 [0.20, 0.22] | 0.25 [0.22, 0.28] | 0.16 [0.15, 0.17] | 0.33 [0.27, 0.38] | 285 [285, 285] | 582 [582, 583] | 0.017 [0.016, 0.018] | 0.652 [0.647, 0.657] |

CPU shares come from the Go runtime's estimates, which update at GC cycles; with GC off they are not meaningful.

## Paired differences (slim minus Python, same round, same memory)

| slim config | memory | records | p50 ms | p99 ms | req/s |
|---|---|---|---|---|---|
| app_slim | 1024 | 1000 | -1.911 [-1.977, -1.845] | -1.75 [-2.16, -1.33] | +327 [+279, +375] |
