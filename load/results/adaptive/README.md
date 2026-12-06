# Queue and quota routing under controlled load

The live Go gateway received every request in the four archived open-loop Poisson traces, at nominal rates of 0.2, 0.5, 1, and 2 requests/s. Each trace contained 200 requests and was reused for all five configurations. Phi/Gemma task assignments and fitted local tasks were fixed from the original RQ1 set. The comparison includes the fitted task gate, its cascade, and that same cascade with the queue, quota, or both features enabled.

Loopback upstreams supplied paired correctness and confidence from the archived RQ1 scores, sampled within task using a deterministic request-ID hash. They used archived per-task RQ2 median service times, one serial local worker, one 12-second extraction straggler per trace if routed local, and forced HTTP 429 for cloud calls on IDs 55–83 and 135–154. Arrival times, service times, and deadlines ran at 0.12× their nominal durations. The same trace and fixtures drive each configuration. These are controlled gateway measurements. The conditions model inference and quotas, so the results are specific to the fixture and do not measure a live provider's throughput or power.

The queue route sums estimated service durations for outstanding local requests and spills a request when its own estimate plus that backlog exceeds the remaining deadline. The quota route records cloud HTTP 429, uses Retry-After when supplied, otherwise cools down for three nominal seconds, and reuses a successful local draft or attempts local inference if it is predicted to fit the remaining deadline. Forced and streaming requests bypass these adaptive decisions.

## Goodput

Each cell is the number of requests that returned HTTP 200 within the deadline and had the correct answer, out of 200. Extraction fixture correctness is scored through a gold answer and a token-F1 threshold of 0.5. The denominator includes late and failed requests.

| Nominal requests/s | Task rule | Rule + cascade | Queue only | 429 only | Queue + 429 |
|---|---:|---:|---:|---:|---:|
| 0.2 | 123 | 123 | 123 | 132 | 132 |
| 0.5 | 123 | 123 | 123 | 130 | 129 |
| 1 | 121 | 121 | 121 | 124 | 123 |
| 2 | 118 | 118 | 120 | 117 | 120 |

Quota fallback provided the clearest improvement at lower load. The combined policy added 9, 6, 2, and 2 on-time correct replies compared with the static cascade, across the four rates. At 2 requests/s both enabled reduced total misses from 16.5% to 10.5%, while estimated carbon per on-time correct reply increased from 0.05647 to 0.06154 gCO₂e. Queue-only matched the combined policy's goodput there with a lower estimated cost of 0.05759 gCO₂e per on-time correct reply. The controlled result supports a conditional gain, with no uniform advantage from enabling both features. Given one trace seed and a maximum dispatch lag of 0.124 nominal seconds (0.015 wall-clock seconds), differences of one or two requests should be treated as descriptive.

Carbon estimates charge 0.084 gCO₂e for each successful cloud inference and the relevant archived RQ2 edge-model/task cost for local calls. Injected rejections are assigned no cloud generation cost. Every attempt remains in the goodput denominator, and the carbon numerator includes calls made for late or unsuccessful requests.

## Reproduction

Build the gateway from its Go module directory, then run `python load/run_adaptive.py <gateway-binary> --output <new-directory>` at the repository root. The per-run directories contain request scores and gateway decisions. [All metrics](summary.csv) · [Replay settings](settings.json)
