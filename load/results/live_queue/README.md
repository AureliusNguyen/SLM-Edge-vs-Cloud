# Live queue spillover on the original 2 requests/s trace

The unchanged 200-request Poisson trace ran at real speed on the RTX 4060 and Groq. Both runs used the frozen Phi/Gemma task assignment, fitted local tasks and confidence thresholds, and warmed both models before timing. The static cascade ran first, followed by a 75-second cooldown and the queue-only cascade. The client measured deadlines from each scheduled arrival, with 2 s for yes/no, classification and extraction and 10 s for math. Extraction counts toward goodput at token F1 ≥ 0.5. The p95 includes all attempts, including fast failures.

| Mode | On-time correct | Deadline misses | HTTP 429 | Other failures | Cloud attempts | Spillovers | p50 s | p95 s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| static-cascade | 122/200 (61.0%) | 55 | 55 | 0 | 106 | 0 | 0.160 | 0.827 |
| queue-only | 125/200 (62.5%) | 53 | 53 | 0 | 106 | 0 | 0.163 | 0.911 |

Queue-only triggered zero spillovers and made the same number of cloud attempts as the static cascade. The observed goodput difference therefore provides no evidence of a spillover benefit in these live runs.

There was one run per mode, and provider quota state and response times can vary over time. A cooldown reduces short-term carryover but cannot equalize the two windows. This paired trace is descriptive. Whole-device and provider energy were outside this live test's scope. The separate controlled replay provides the scenario-based carbon estimates.

[Summary CSV](summary.csv) · [Static requests](static-cascade/requests.csv) · [Queue-only requests](queue-only/requests.csv)
