# Cold-start model (first_reply)

Fitted on 7 configurations, 70 launches; M_eff = max(M, 1.0) GiB; 2000 bootstrap replicates.

| coefficient | estimate | 95% CI |
|---|---|---|
| constant (s) | 0.377 | [0.354, 0.399] |
| per MiB of EIF (ms) | 10.651 | [10.612, 10.704] |
| per GiB of memory (s) | 0.368 | [0.364, 0.372] |

R² on configuration medians = 0.99995; largest in-sample error 27 ms.

## Held-out

| config | n | predicted s (95% CI) | measured p50 s | p95 s | error ms |
|---|---|---|---|---|---|
| app_pad0 183.0 MiB m1024 | 10 | 2.694 [2.680, 2.710] | 2.713 | 2.721 | +19 |
| app_pad0 183.0 MiB m3072 | 10 | 3.430 [3.419, 3.441] | 3.433 | 3.446 | +4 |
| app_slim 20.5 MiB m1024 | 10 | 0.963 [0.943, 0.982] | 1.006 | 1.007 | +43 |
| app_slim 20.5 MiB m3072 | 10 | 1.699 [1.681, 1.715] | 1.625 | 1.638 | -74 |
| app_slim_nokms 8.0 MiB m1024 | 20 | 0.830 [0.809, 0.849] | 1.006 | 1.007 | +176 |
| app_slim_nokms 8.0 MiB m1280 | 10 | 0.922 [0.902, 0.941] | 1.135 | 1.143 | +213 |
| app_slim_nokms 8.0 MiB m2048 | 10 | 1.198 [1.178, 1.215] | 1.137 | 1.146 | -61 |
| app_slim_nokms 8.0 MiB m2560 | 10 | 1.382 [1.363, 1.399] | 1.493 | 1.509 | +111 |
| app_slim_nokms 8.0 MiB m3072 | 10 | 1.566 [1.547, 1.582] | 1.499 | 1.505 | -67 |
