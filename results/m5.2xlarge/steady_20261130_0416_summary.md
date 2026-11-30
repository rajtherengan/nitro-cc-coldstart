# Steady state, 20 runs (gateway)

Boundary: end to end through the parent HTTP gateway; 8 clients. Latency: 1000 requests per size after 100 warm-up. Batch: 0 requests of 1000 records timed from launch. Means over runs with 95% t-intervals. 'ready' = time from launch to key unwrapped and the gateway pool initialised.

## Per-request latency

| config | records | p50 ms | p99 ms | req/s | service p50 ms |
|---|---|---|---|---|---|
| app m1024 | 1 | 5.528 [5.283, 5.772] | 15.49 [13.90, 17.08] | 797 [697, 898] | 0.051 [0.050, 0.051] |
| app m1024 | 10 | 5.399 [5.170, 5.627] | 15.20 [14.58, 15.82] | 746 [669, 823] | 0.060 [0.059, 0.060] |
| app m1024 | 100 | 5.432 [5.141, 5.722] | 15.69 [14.47, 16.91] | 677 [626, 728] | 0.138 [0.136, 0.139] |
| app m1024 | 1000 | 11.110 [10.726, 11.495] | 25.94 [24.83, 27.05] | 628 [572, 685] | 1.028 [1.007, 1.049] |
| app_slim m1024 | 1 | 5.169 [4.939, 5.399] | 13.70 [12.84, 14.56] | 777 [723, 830] | 0.013 [0.013, 0.013] |
| app_slim m1024 | 10 | 4.896 [4.648, 5.144] | 12.84 [12.26, 13.42] | 719 [681, 757] | 0.025 [0.025, 0.026] |
| app_slim m1024 | 100 | 5.804 [5.436, 6.171] | 15.41 [14.27, 16.56] | 668 [597, 738] | 0.168 [0.166, 0.170] |
| app_slim m1024 | 1000 | 13.071 [12.284, 13.858] | 48.42 [44.76, 52.07] | 501 [488, 514] | 1.941 [1.917, 1.965] |

## Stage times at 1000 records (us)

| config | frame_decode | b64 | decrypt | records_decode | aggregate |
|---|---|---|---|---|---|
| app m1024 | 104 [102, 105] | 88 [88, 89] | 36 [36, 37] | 668 [660, 675] | 121 [120, 123] |
| app_slim m1024 | 698 [688, 709] | 123 [122, 124] | 32 [31, 33] | 1738 [1716, 1761] | 5 [5, 5] |

## Go runtime over the measured window at 1000 records

| config | GC cycles | GC pause p99 ms | GC pause max ms | sched p99 ms | sched max ms | KB alloc/req | objects/req | GC CPU share | busy share |
|---|---|---|---|---|---|---|---|---|---|
| app_slim m1024 | 99 [98, 100] | 1.67 [0.70, 2.65] | 3.64 [2.51, 4.77] | 20.13 [18.24, 22.03] | 30.20 [26.51, 33.88] | 285 [285, 285] | 580 [580, 581] | 0.028 [0.025, 0.031] | 0.982 [0.958, 1.006] |

CPU shares come from the Go runtime's estimates, which update at GC cycles; with GC off they are not meaningful.

## Paired differences (slim minus Python, same round, same memory)

| slim config | memory | records | p50 ms | p99 ms | req/s |
|---|---|---|---|---|---|
| app_slim | 1024 | 1 | -0.358 [-0.639, -0.078] | -1.79 [-3.98, +0.40] | -20 [-151, +110] |
| app_slim | 1024 | 10 | -0.503 [-0.769, -0.237] | -2.36 [-3.19, -1.54] | -27 [-109, +56] |
| app_slim | 1024 | 100 | +0.372 [+0.030, +0.714] | -0.28 [-2.01, +1.46] | -9 [-91, +72] |
| app_slim | 1024 | 1000 | +1.961 [+1.000, +2.921] | +22.48 [+18.24, +26.72] | -127 [-186, -69] |
