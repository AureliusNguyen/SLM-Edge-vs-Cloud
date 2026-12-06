# Instrumented serial gateway comparison

The three policies ran the same 100 new prompts in the same order, with 25 prompts per task. Normalized matches against the original RQ1 prompts, archived load traces, and earlier 200-prompt holdout were excluded. Routing rules and confidence thresholds were frozen before collecting answers. Phi-only and multi-local forced the mapped local model. Multi-cascade used the unforced live gateway with Groq.

The gateway sampled CPU-package and GPU-board power using LibreHardwareMonitor and nvidia-smi and measured each mode's 30-second idle baseline after warm-up. Client latency includes the complete HTTP response. Calls were serial with a 350 ms gap and a 512-token cap. Reported edge energy is the signed above-idle request-window integral. It excludes between-call and post-request energy. The combined carbon estimate uses 420 g/kWh at the edge and 0.084 g per successful cloud response, from the 0.24 Wh low-cloud scenario. It excludes cloud generation energy for rejected calls.

| Policy | Score | Failures | Cloud attempts / successes | p50 / p95 (s) | Idle (W) | Mean edge energy (J) | Estimated operational gCO₂e / attempt |
|---|---:|---:|---:|---:|---:|---:|---:|
| phi-local | 0.7596 | 0 | 0 / 0 | 0.242 / 3.328 | 49.7 | 72.62 | 0.00847 |
| multi-local | 0.7826 | 0 | 0 / 0 | 0.283 / 2.756 | 55.0 | 59.05 | 0.00689 |
| multi-cascade | 0.8326 | 0 | 25 / 25 | 0.322 / 3.379 | 45.3 | 76.59 | 0.02994 |

Scores use token F1 for extraction and exact task correctness for other tasks; failed attempts score zero. The policies were run once, sequentially, with separate idle baselines. Short responses can be shorter than the nominal 200 ms sampling interval. Signed negative readings are retained as measurement noise around the baseline. The source CSV reports their counts. The excluded cascade pilot sent an Ollama-only keep-alive field, which Groq rejected. The reported cascade is a complete rerun on the same 100 prompts after removing that field.

[Summary](summary.csv) · [Prompt sources and IDs](questions.json) · [Phi-only](phi-local/requests.csv) · [Multi-local](multi-local/requests.csv) · [Multi-cascade](multi-cascade/requests.csv)
