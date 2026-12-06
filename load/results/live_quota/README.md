# Real-provider 429 fallback at 2 requests/s

We ran the archived 200-request Poisson trace at its original speed against the warmed Phi/Gemma pair on the RTX 4060 and real Groq. The fitted task gate and thresholds were frozen. The only added flags were quota fallback, and then queue spillover plus quota fallback. Both new configurations used the same trace. A 75-second cooldown separated the two runs. The static and queue-only rows come from the earlier live study of that same trace. There is one live run per configuration, under provider quotas that may vary between sessions.

| Configuration | On-time correct | Deadline misses | Provider HTTP 429 | Final HTTP 429 | Cloud attempts | Successful local fallbacks | On-time correct fallbacks | Queue spills | All-attempt p95 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Static cascade | 122/200 | 55 | 55 | 55 | 106 | 0 | 0 | 0 | 0.827 s |
| Queue only | 125/200 | 53 | 53 | 53 | 106 | 0 | 0 | 0 | 0.911 s |
| 429 only | 134/200 | 46 | 19 | 31 | 70 | 24 | 13 | 0 | 9.729 s |
| Queue + 429 | 141/200 | 39 | 16 | 36 | 66 | 28 | 25 | 8 | 5.415 s |

Provider HTTP 429 counts an actual cloud call followed by a quota rejection, including when the request ultimately succeeded locally. Final HTTP 429 counts the client-visible outcome. It can include a gateway cooldown response with no accompanying cloud attempt. A successful local fallback can arrive after its deadline or score below the correctness criterion. For extraction, the goodput criterion is token F1 ≥ 0.5, consistent with the earlier live runs.

The combined configuration recorded 141 on-time correct responses and 19.5% deadline misses in the follow-up session. The earlier static run recorded 122 and 27.5%, respectively. Provider rejection fractions were 51.9% in the earlier static run, 27.1% in the later quota-only run, and 24.2% in the later combined run. These fractions are conditional on attempted cloud calls. Cooldown and rerouting change which calls reach the provider, so these rates alone cannot identify a change in quota or isolate the effect of the policy. It recovered 25 on-time correct requests via local fallback. Its all-attempt p95 increased from 0.827 s to 5.415 s; immediate quota failures in the static run count as short attempts, while a local fallback can take seconds. The observed goodput change describes this comparison. With one trace run per mode and varying cloud quotas, the size of the difference is not a deployment-independent estimate. The maximum dispatch lag in the two new runs was 3.1 ms.

Reproduce the new pair with `python load/run_live_queue.py <gateway-binary> --output <new-directory> --modes 429-only queue+429` after starting the warmable Ollama server and configuring Groq. The experiment did not meter power under load.

[Joined metrics](comparison.csv) · [429-only client rows](429-only/requests.csv) · [Combined client rows](queue+429/requests.csv) · [Earlier live baselines](../live_queue/README.md)
