# Two-model specialist routing

## Held-out replay

Run from the repository root with `python rq3/rq3_specialist.py`. The script reuses RQ3's 50 repeated two-fold splits of the existing 400 matched questions. Each fold trains on 50 questions and tests on the other 50 in each of four tasks. The candidate pool includes Llama 3.2 3B, Qwen3 1.7B with thinking off, Phi-3.5 mini, and Gemma 2 2B. The replay checks the question and reference alignment across model runs and checks the extraction judge's ordering.

For each training fold, enumerate the six two-model pairs. Choose the pair with the highest mean training accuracy when each task uses the more accurate member of the pair. Bind each task to that member. Fit its task-specific confidence threshold at the existing 0.02 absolute training accuracy tolerance versus cloud. Fit the two-task local rule using the smallest training accuracy gaps to cloud. Fixed candidate and task order break ties. The combined policy cascades only on the two tasks assigned local by the fitted rule. The four policies and all fitted single-model baselines are scored on the same held-out questions.

| Policy | Held-out accuracy | Cloud calls | gCO₂e/request, low | gCO₂e/request, upper | Modelled latency (s) |
|---|---:|---:|---:|---:|---:|
| Multi-local | 84.05% | 0.00% | 0.00779 | 0.00779 | 0.579 |
| Multi-fit-rule | 88.07% | 50.00% | 0.04325 | 2.86848 | 0.372 |
| Multi-cascade | 87.96% | 24.88% | 0.02887 | 1.31087 | 0.717 |
| Multi-rule+cascade | 89.25% | 55.77% | 0.04815 | 3.03741 | 0.396 |
| Training-selected single, all local | 76.68% | 0.00% | 0.00865 | 0.00865 | 0.538 |
| Training-selected single, fitted rule | 88.39% | 50.00% | 0.04296 | 2.94478 | 0.360 |
| Training-selected single, cascade | 88.18% | 54.67% | 0.05098 | 2.82304 | 0.660 |
| Training-selected single, fitted rule + cascade | 89.85% | 54.39% | 0.04661 | 3.07970 | 0.374 |
| Always cloud | 91.50% | 100.00% | 0.08462 | 4.26339 | 0.500 |

Phi and Gemma were selected in all 100 training folds. Phi took math in 100 folds and yes/no in 93. Gemma took classification in all 100 and extraction in 89. The 84.05% held-out score is 0.45 percentage points below the 84.50% descriptive full-sample assignment and 7.37 points above the policy-selected pure-local baseline (corrected 95% CI [2.41, 12.33]). The half-cloud reference selects the single model independently within each training fold and reaches 88.39%.

Multi-local and multi-cascade extend the carbon–accuracy frontier under the low cloud-energy assumption. Multi-cascade reaches 87.96% accuracy with 24.88% cloud calls, and its modelled latency of 0.717 s is about 43% higher than always-cloud (0.500 s). The training-selected single-model fitted policies achieve higher mean accuracy and lower mean estimated carbon than their original specialist counterparts under the low estimate. The corrected accuracy intervals include zero. [Paired uncertainty and matched baselines](uncertainty/README.md) Repeated folds reuse questions, and the spread across folds in the CSV is descriptive. An independent dataset would test generalization.

## Policy-specific model selection

The supplementary replay ranks each candidate single model or pair by that policy's training-fold routed accuracy, then by lower training estimated carbon under the low cloud-energy scenario and lower training modelled latency. The fitted rule, confidence thresholds, and each pair's task assignments are all trained within the fold. Within a candidate pair, task assignment still uses local task accuracy, so the ablation isolates the pair-selection objective. The winners are evaluated once on the paired held-out fold under both energy scenarios.

| Policy | Selected single accuracy | Selected pair accuracy | Selected single low gCO₂e | Selected pair low gCO₂e |
|---|---:|---:|---:|---:|
| Always local | 76.68% | 84.05% | 0.00865 | 0.00779 |
| Fitted task rule | 88.39% | 87.56% | 0.04296 | 0.04315 |
| Cascade | 88.18% | 87.25% | 0.05098 | 0.02849 |
| Fitted task rule + cascade | 89.85% | 89.43% | 0.04661 | 0.04596 |

Selecting the pair by routed training accuracy decreased the fitted task-rule score from 88.07% to 87.56%, compared with 88.39% for the training-selected single model. Under the fitted rule plus cascade, the selection change raised the pair's score from 89.25% to 89.43%. The selected single model scored 89.85%. The corresponding low-scenario carbon estimates were 0.04596 for the pair and 0.04661 gCO₂e per request for the single model. The supplementary CSV also includes training-selected single-model baselines for the original fixed task rule and fixed rule plus cascade.

[Policy-selection averages](policy_selection_averages.csv) · [Fold choices and scores](policy_selection_folds.csv)

Carbon and latency use the archived RQ2 single-model GPU measurements and Wi-Fi cloud profile. The low scenario assumes 0.24 Wh per cloud call. The upper scenario uses 83.1 Wh per thousand output tokens. An escalated request pays for both tiers. The replay excludes measured dual-residency idle overhead, switching, and queueing.

![Held-out accuracy versus carbon and latency](specialist_frontier.png)

[Policy means](policy_averages.csv) · [Fold metrics](fold_scores.csv) · [Pairs, task assignments, rules, and confidence thresholds](fold_choices.csv)

## Live GPU residency

An isolated Ollama 0.40.18 server used the same archived Phi-3.5 mini and Gemma 2 2B tags on the RTX 4060 Laptop GPU (8,188 MiB). The initial installed Ollama run retained both models on CPU because its CUDA backend DLL was missing. The GPU run used the same-version official Windows portable archive after verifying the published SHA-256. The GPU server log confirms CUDA discovery, complete layer offload for both models, and `OLLAMA_MAX_LOADED_MODELS=2`. Each model used one parallel request slot, 4,096 context tokens, a 128-token generation cap, and a 15-minute keep-alive. [Ollama release and checksum](https://github.com/ollama/ollama/releases/expanded_assets/v0.40.18) · [Ollama residency settings](https://docs.ollama.com/faq)

The CPU attempt was excluded from every GPU measurement below. Its data are retained only as a diagnostic record. The residency test measured memory and model-load timing. The routing latency and carbon figures above come from offline replay.

After one cold call per model, we issued eight serial alternating rounds, using Phi for yes/no and math and Gemma for classification and extraction. After all 16 warm requests, `ollama ps` listed both models at 100% GPU and `/api/ps` reported 4,096 context tokens for each. Nvidia-smi showed 5,917 MiB used at every post-request sample, against 15 MiB before loading. The whole-device increase was 5,902 MiB. Ollama reported 3,634 MiB for Phi and 1,836 MiB for Gemma. These are sampled resident allocations. The whole-device readings include runtime overhead and do not partition weights, KV cache, and CUDA contexts or measure transient peaks.

| Model | Cold load (ms) | Warm median (ms) | Warm range (ms) | Warm requests |
|---|---:|---:|---:|---:|
| Phi-3.5 mini | 2,606.686 | 5.754 | 5.130–6.104 | 8 |
| Gemma 2 2B | 1,826.162 | 5.726 | 5.337–8.606 | 8 |

The combined warm median was 5.749 ms. The server logged only the two initial model loads. Sustained residency and the millisecond-scale warm load times indicate that alternating requests did not repeatedly evict weights in this setup. The probe used serial requests directly to Ollama. It establishes hardware feasibility at the tested context length and concurrency. [Chat timing API](https://docs.ollama.com/api/chat) · [Running models API](https://docs.ollama.com/api/ps)

To repeat, start an Ollama server on a loopback port with `OLLAMA_MAX_LOADED_MODELS=2` and `OLLAMA_NUM_PARALLEL=1`, then run `python rq3/check_dual_residency.py --host http://127.0.0.1:11437 --output <directory>`. The script uses the existing RQ1 dataset cache and captures the client CSV, API snapshots, CLI output, and GPU memory readings.

[GPU request timings](residency_gpu_verified/requests.csv) · [GPU snapshots](residency_gpu_verified/snapshots.json) · [GPU server log](residency_gpu_verified/server.log) · [Initial CPU diagnostic](residency/snapshots.json)

## Local A/B power and latency

The direct Ollama A/B test compared Phi alone with the Phi/Gemma specialist on the same 48 prompts in four serial blocks. The energy measurements cover CPU package and GPU board power. The [A/B report](local_ab_completed/README.md) includes the separate sampled idle minima, pre/post idle averages, latency percentiles, and paired energy differences.
