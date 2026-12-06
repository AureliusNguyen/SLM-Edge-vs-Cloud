# Paired uncertainty for specialist routing

Run `python rq3/specialist_uncertainty.py` from the repository root. The script uses NumPy and SciPy and reads saved per-fold and per-prompt results.

## Original repeated two-fold cross-validation

Each headline single-model comparator selects a model within the matching training fold and routing family. Selection maximizes routed training accuracy, then favors lower estimated carbon under the low scenario and lower modelled latency. The specialist rows are from the original pair selector. Matching by repeat and fold preserves the paired test set.

The corrected repeated two-fold interval uses the sample variance of 100 paired fold differences, with standard error sqrt((1/100 + 200/200) × variance), and 99 degrees of freedom. The correction accounts approximately for dependence from overlapping folds. All reported intervals are pointwise. The carbon intervals condition on fixed cloud-energy assumptions. [Bouckaert and Frank (2004)](https://ml.cms.waikato.ac.nz/publications/2004/bouckaert-frank.pdf)

| Specialist vs. training-selected comparator | Difference | 95% CI |
|---|---:|---:|
| Multi-local vs. always-local, accuracy | +7.37 pp | +2.41 to +12.33 pp |
| Multi-fit-rule vs. fit-rule, accuracy | −0.32 pp | −4.15 to +3.51 pp |
| Multi-cascade vs. cascade, accuracy | −0.22 pp | −4.94 to +4.51 pp |
| Multi-cascade vs. cascade, cloud-call share | −29.79 pp | −62.87 to +3.29 pp |
| Multi-rule+cascade vs. fit-rule+cascade, accuracy | −0.60 pp | −4.01 to +2.81 pp |
| Multi-cascade vs. fit-rule, upper-scenario operational carbon | −1.63 gCO₂e/request | −2.51 to −0.76 |

## Independent 200-prompt cohort

The percentile bootstrap resamples the same prompt IDs for both policies within each of four equally sized task strata, preserving the 50-per-task mix. It uses 20,000 draws and seed 5890. The score combines extraction token F1 with correctness for the other tasks. The intervals describe the frozen policies on this benchmark mix using the paired outcomes.

| Comparison | Difference | 95% CI |
|---|---:|---:|
| Multi-cascade minus always-cloud, score | −1.96 pp | −5.79 to +1.81 pp |
| Multi-cascade minus always-cloud, cloud-call share | −74.00 pp | −79.50 to −68.50 pp |
| Multi-cascade minus multi-local, score | +5.39 pp | +2.00 to +8.99 pp |

The always-cloud score comparison does not establish noninferiority. Direct single-model replies now support two additional paired comparisons:

| Comparison | Difference | 95% CI |
|---|---:|---:|
| Multi-local minus Phi-only, score | +4.05 pp | −0.49 to +8.68 pp |
| Multi-local minus Gemma-only, score | +8.00 pp | +3.50 to +12.50 pp |

Phi was selected on the original 400 training prompts. [Direct single-model results](../holdout/SINGLE_MODEL_BASELINES.md)

[All point estimates and intervals](comparison_intervals.csv)
