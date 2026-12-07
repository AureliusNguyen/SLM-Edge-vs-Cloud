# Always-local rerun with the 512-token cap

Same Poisson traces (seed 1, uniform task mix, 0.2 to 2 requests/s) and the same Llama 3.2 3B
GPU setup as `../always-local/`, rerun after the gateway started capping local answers at 512
tokens (`gateway/tokencap.go`). The original uncapped runs are kept unchanged in
`../always-local/`. The task rule was not rerun.

| Rate (req/s) | Misses, no cap | Misses, cap | p95 s, no cap | p95 s, cap | Answers cut off |
|---:|---:|---:|---:|---:|---:|
| 0.2 | 1.5% | 1.5% | 2.30 | 2.29 | 0 |
| 0.5 | 22.0% | 2.5% | 31.76 | 2.53 | 1 |
| 1 | 3.0% | 4.0% | 2.39 | 2.45 | 0 |
| 2 | 76.0% | 67.0% | 46.07 | 7.40 | 1 |

`python3 load/plot_cap512.py` prints this table and writes `../always_local_cap512.png`.
