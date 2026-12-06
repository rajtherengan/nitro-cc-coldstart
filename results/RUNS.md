# Runs behind the IEEE Access article

Each run is one `phases_*` (start-up) or `steady_*` (steady-state) file set: `.csv` per
launch, `.jsonl` raw marks and kernel log, `.env.txt` instance, kernel, allocator and
configuration. Section, table and figure numbers refer to the manuscript; S-numbers
to its supplementary material (Table S1 is the experiment inventory).

## m5.2xlarge (Sections V-A to V-K)

| Run | What it is | Configurations | Used in |
|---|---|---|---|
| phases_20261128_1938 | Image-size sweep | app_pad0/64/128/256/384/512, 3 GiB | Fig. 1, Table 2, model fit (Tables 3, 4) |
| phases_20261128_1950 | Random vs. zero padding | pad256, pad512 and their _zero variants, 3 GiB | Sec. V-C (image content) |
| phases_20261128_2027 | Memory sweep | pad256 at 2, 4, 8 GiB | Model fit (Tables 3, 4) |
| phases_20261128_2033, _2039 | vCPU sweep, two runs | pad256, 4 GiB, 2/4/6 vCPUs | Sec. V-C (vCPUs) |
| phases_20261128_2153 | Key release, app 3 GiB | 10 launches, all failed (KMS refused: key-policy error) | **Invalid**, not analysed |
| phases_20261128_2159, _2201 | Key release, app 3 GiB | 10 launches each (medians 4.732, 4.774 s) | Sec. V-D (earlier runs) |
| phases_20261128_2229 | Key release, slim 1 and 3 GiB | 10 launches each | **Superseded** by 20261129_1952 and _2344, not analysed |
| phases_20261128_2217 | Slim boot, single-probe alignment | pad0, slim_nokms, slim at 512/1024/3072 MiB | **Superseded** by 20261129_1853, not analysed |
| phases_20261128_2228 | Slim boot | one round only | **Aborted**, not analysed |
| phases_20261129_1853 | Slim boot, five-probe alignment | pad0, slim_nokms, slim at 512/1024/3072 MiB; pad0 at 512 MiB fails (E39) | Table 5 (pad0 and slim rows), Table S2 (512, 1024, 3072 MiB) |
| phases_20261129_1952 | Key release, app and slim, 1 and 3 GiB | 10 launches each (app 3 GiB: 4.738 s) | Sec. V-D (earlier runs) |
| phases_20261129_2059 | Memory boundaries | pad256 and slim_nokms, 768-2560 MiB; pad256 at 768-1536 MiB fails (E39) | Table 5 (pad256 rows), Table S2 (768-2560 MiB) |
| phases_20261129_2344 | Key release, both images, 1 and 3 GiB | 50 launches each | Table 6, Fig. 3, Table 9 (m5 column) |
| attest_20261129_1852 | Attestation checks | app, app_slim, modified image, parent | Table 7 |
| attest_20261129_2213 | Attestation control | modified image with its PCR0 admitted | Table 7 (control row) |
| latency_python.txt, latency_slim.txt | Early per-request latency (bench/latency.py) | | **Superseded** by the steady_* runs, not analysed |
| steady_20261130_0018 | Steady state over vsock, 1 and 3 GiB | 8 clients, 4 sizes, 10 rounds | Sec. V-G, Table 8, Tables S3, S7 |
| steady_20261130_0312 | Go GC settings | GOGC 100/400/off | Sec. V-H, Table S4 |
| steady_20261130_0335 | Batches to 50,000 requests | slim 1 GiB vs. Python 3 GiB | Sec. V-J, Fig. 5 |
| steady_20261130_0416 | Steady state through the HTTP gateway | 1 GiB, 10 rounds | Sec. V-K, Table S6 |
| steady_20261130_1559 ... _1627 | Clients x vCPUs (15 runs) | clients 1-16 x vCPUs 2/4/6 | Sec. V-I, Fig. 4, Table S5; index in `contention_m5.2xlarge_runs.txt` |

Launches that failed in a run (an image too large for its memory, nitro-cli E39) are
kept in the CSV with `ok=0` and excluded from the analysis. Superseded, aborted and
invalid runs are kept for completeness and counted in Table S1.

## c7i.2xlarge and m7a.2xlarge (Section VI)

| Sweep | c7i.2xlarge | m7a.2xlarge | What it is | Used in |
|---|---|---|---|---|
| A | phases_20261130_1356 | phases_20261130_1455 | Size: pad0/128/256/512, 3 GiB | Model fit, Table 9, Fig. 2 |
| B | phases_20261130_1402 | phases_20261130_1459 | Memory: pad256 at 1, 2, 4, 8 GiB (1 GiB fails, E39) | Model fit, Table 9, Fig. 2 |
| C | phases_20261130_1406 | phases_20261130_1503 | Boundaries: slim_nokms 1024-2560 MiB | Held-out, Table 9, Fig. 2 |
| D | phases_20261130_1409 | phases_20261130_1505 | Slim boot: pad0, slim_nokms, slim at 1 and 3 GiB | Held-out, Table 9, Fig. 2 |
| E | phases_20261130_1427 | phases_20261130_1522 | Key release: app and slim at 1 and 3 GiB, 20 launches | Table 9 |

Model fits: `model_fit_<instance>/`. The c7i.2xlarge runs, and m5.2xlarge runs with
slim images at 1 GiB or less, were taken with the 1 s connect timeout described in
Section IV; refit with `bench/fit_model.py --mem ceil --unclamp` to apply the correction. The
m7a.2xlarge runs used the fixed harness.
