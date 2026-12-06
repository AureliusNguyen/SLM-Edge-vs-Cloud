# Independent specialist holdout

The 200 prompts contain 50 examples per task from the same four benchmark datasets. A seeded draw from dataset rows excluded normalized question/article matches to the archived RQ1 candidate responses and original load traces, and removed duplicate prompt identities within the study. Dataset names and source row indices are saved. Task assignments, the fitted rule, and confidence thresholds were locked using only the original 400 RQ1 questions before sampling.

We collected actual Phi/Gemma responses through the Go gateway on the RTX 4060 and actual gpt-oss-120b responses from Groq on every prompt. Policies were then replayed over the paired responses with the frozen thresholds. The cloud column counts calls the deployed policy would make. The collection itself acquired a cloud answer for each prompt. Extract scores use token F1 rather than a model judge, and the overall metric is the mean of four equally represented tasks. Timing and carbon are outside the scope of this independent quality test.

| Policy | Overall score | Yes/no | Classify | Extract F1 | Math | Cloud calls |
|---|---:|---:|---:|---:|---:|---:|
| multi-local | 0.7978 | 0.860 | 0.740 | 0.771 | 0.820 | 0/200 (0.0%) |
| always-cloud | 0.8713 | 0.940 | 0.800 | 0.805 | 0.940 | 200/200 (100.0%) |
| multi-fit-rule | 0.8478 | 0.940 | 0.740 | 0.771 | 0.940 | 100/200 (50.0%) |
| multi-cascade | 0.8516 | 0.940 | 0.780 | 0.767 | 0.920 | 52/200 (26.0%) |
| multi-rule+cascade | 0.8566 | 0.940 | 0.780 | 0.767 | 0.940 | 107/200 (53.5%) |

Local HTTP failures: 0. Local responses with token confidence: 200/200.

[Frozen policy](policy.json) · [Question identities and sources](questions.json) · [Policy-level scores](policy_answers.csv) · [Local gateway trace](gateway.jsonl)

## Same-metric comparison with the original cohort

The original RQ1 replies have also been scored using token F1 for extraction and exact correctness for the other tasks. The original cross-fit values retain the original fold-specific, judge-trained routing decisions, and only rescore the selected replies. The in-sample original column instead applies the single frozen policy evaluated on the independent prompts. These columns distinguish changes in metric from changes in policy training or cohort. Run `python rq3/compare_holdout_metric.py` to reproduce the comparison.

| Policy | Original cross-fit | Frozen on original | Frozen on independent |
|---|---:|---:|---:|
| Multi-local | 80.93% | 81.21% | 79.78% |
| Multi-fit-rule | 84.93% | 85.96% | 84.78% |
| Multi-cascade | 84.79% | 86.21% | 85.16% |
| Multi-rule+cascade | 86.06% | 87.21% | 85.66% |
| Always-cloud | 88.41% | 88.41% | 87.13% |

[Same-metric comparison CSV](metric_comparison.csv) · [Original fold-level scores](original_metric_folds.csv)

## Direct single-model baselines

Phi-only and Gemma-only have also completed the same 200 prompts on the RTX 4060, with zero cloud calls. The paired comparison against the frozen specialists is in the [single-model follow-up](SINGLE_MODEL_BASELINES.md).
