# Cold-start model (first_reply)

Fitted on 7 configurations, 70 launches; M_eff = ceil(M) GiB; 2000 bootstrap replicates.

| coefficient | estimate | 95% CI |
|---|---|---|
| constant (s) | 0.478 | [0.460, 0.512] |
| per MiB of EIF (ms) | 8.368 | [8.343, 8.391] |
| per GiB of memory (s) | 0.151 | [0.140, 0.154] |

R² on configuration medians = 0.99961; largest in-sample error 51 ms.

## Held-out

| config | n | predicted s (95% CI) | measured p50 s | p95 s | error ms |
|---|---|---|---|---|---|
| app_pad0 183.0 MiB m1024 | 10 | 2.161 [2.148, 2.183] | 2.176 | 2.185 | +15 |
| app_pad0 183.0 MiB m3072 | 10 | 2.463 [2.454, 2.470] | 2.451 | 2.462 | -12 |
| app_slim 20.5 MiB m1024 | 10 | 0.801 [0.786, 0.825] | 0.765 | 0.773 | -36 |
| app_slim 20.5 MiB m3072 | 10 | 1.103 [1.091, 1.113] | 1.065 | 1.071 | -38 |
| app_slim_nokms 8.0 MiB m1024 | 20 | 0.696 [0.681, 0.720] | 0.656 | 0.660 | -40 |
| app_slim_nokms 8.0 MiB m1280 | 10 | 0.847 [0.834, 0.862] | 0.802 | 0.810 | -46 |
| app_slim_nokms 8.0 MiB m2048 | 10 | 0.847 [0.834, 0.862] | 0.800 | 0.822 | -47 |
| app_slim_nokms 8.0 MiB m2560 | 10 | 0.999 [0.986, 1.009] | 0.951 | 0.954 | -48 |
| app_slim_nokms 8.0 MiB m3072 | 10 | 0.999 [0.986, 1.009] | 0.952 | 0.960 | -46 |
