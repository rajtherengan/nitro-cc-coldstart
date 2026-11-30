# Cold-start model (first_reply)

Fitted on 9 configurations, 90 launches; M_eff = max(M, 1.0) GiB; 2000 bootstrap replicates.

| coefficient | estimate | 95% CI |
|---|---|---|
| constant (s) | 0.475 | [0.436, 0.509] |
| per MiB of EIF (ms) | 13.925 | [13.801, 13.989] |
| per GiB of memory (s) | 0.453 | [0.448, 0.459] |

R² on configuration medians = 0.99997; largest in-sample error 33 ms.

## Held-out

| config | n | predicted s (95% CI) | measured p50 s | p95 s | error ms |
|---|---|---|---|---|---|
| app_pad0 175.2 MiB m1024 | 10 | 3.367 [3.340, 3.382] | 3.369 | 3.371 | +1 |
| app_pad0 175.2 MiB m3072 | 10 | 4.272 [4.250, 4.283] | 4.247 | 4.273 | -25 |
| app_slim 20.5 MiB m512 | 10 | 1.213 [1.178, 1.242] | 1.106 | 1.117 | -107 |
| app_slim 20.5 MiB m1024 | 10 | 1.213 [1.178, 1.242] | 1.108 | 1.114 | -105 |
| app_slim 20.5 MiB m3072 | 10 | 2.118 [2.086, 2.148] | 1.969 | 1.977 | -149 |
| app_slim_nokms 7.9 MiB m512 | 10 | 1.038 [1.002, 1.067] | 1.005 | 1.006 | -32 |
| app_slim_nokms 7.9 MiB m1024 | 10 | 1.038 [1.002, 1.067] | 1.005 | 1.006 | -32 |
| app_slim_nokms 7.9 MiB m3072 | 10 | 1.943 [1.910, 1.974] | 1.802 | 1.810 | -141 |
