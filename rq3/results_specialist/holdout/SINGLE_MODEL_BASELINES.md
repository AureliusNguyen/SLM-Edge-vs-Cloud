# Independent 200 prompts with complete single-model baselines

We reran the exact independent cohort with Phi-only and Gemma-only via the same Go gateway and RTX 4060. Each run used the original OpenAI-style request settings: temperature 0, 4,096-token output cap, and requested log probabilities. GPU residency was verified before and after each run. No cloud calls were required for the new baselines. The specialist outcomes are the previously recorded per-prompt local responses. Inference was collected in separate sessions, so this comparison reports quality only.

The primary pure-local baseline is **phi-only**, chosen by mean task accuracy on the original 400 training prompts across the four candidate SLMs. The other single model is shown as a named comparator. Scores use exact correctness for yes/no, classification, and math, with token F1 for extraction and zero for failed requests.

| Policy | Overall | Yes/no | Classify | Extract F1 | Math | HTTP failures |
|---|---:|---:|---:|---:|---:|---:|
| phi-only | 75.73% | 0.880 | 0.580 | 0.769 | 0.800 | 1 |
| gemma-only | 71.78% | 0.820 | 0.740 | 0.771 | 0.540 | 0 |
| multi-local | 79.78% | 0.860 | 0.740 | 0.771 | 0.820 | 0 |

## Paired differences

| Specialist minus baseline | Difference (percentage points) | 95% CI |
|---|---:|---:|
| Multi-local minus phi-only | +4.05 | [-0.49, +8.68] |
| Multi-local minus gemma-only | +8.00 | [+3.50, +12.50] |

As a same-collection sensitivity check, applying the frozen task mapping to the two newly collected single-model answer sets yields 79.78%. The recombined and earlier live specialist scores agree on 196/200 individual prompts. The recombined score comes from stored answers.

The bootstrap resamples paired prompts within each of the four task strata. There are 20,000 draws, with seed 5890. Intervals are pointwise.

[Per-prompt single-model scores](single_model_policy_answers.csv) · [Summary CSV](single_model_summary.csv) · [Existing specialist results](README.md)
