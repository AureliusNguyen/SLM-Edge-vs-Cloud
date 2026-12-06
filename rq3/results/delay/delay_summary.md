# Live runs with an injected cloud delay

Gateway on the GPU laptop (Llama 3.2 3B local, gpt-oss-120b on Groq over Wi-Fi), 25 questions per task, `-cloud-delay` added to every cloud call. Score uses F1 for extract and exact correctness for the other tasks. Latency and score are conditional on receiving an answer. The full-cohort score bounds assign each missing answer a score of 0 or 1. Device energy is above idle (LibreHardwareMonitor + nvidia-smi), and carbon includes an estimated 0.24 Wh per cloud call. Gateway metrics are suppressed when successful log entries and client answers cannot be reconciled by count and task/tier totals.

| policy | cloud delay | answered | 429 | other failure | no CSV row | observed score | full-cohort score bounds | answered locally | escalated | median s | mean s | device Wh/req | gCO2e/req |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| task-rule | 0ms | 100/100 | 0 | 0 | 0 | 0.871 | 0.871–0.871 | 50% | 0% | 0.29 | 0.37 | 0.0011 | 0.0425 |
| rule+cascade | 0ms | 100/100 | 0 | 0 | 0 | 0.905 | 0.905–0.905 | 24% | 26% | 0.44 | 0.48 | 0.0014 | 0.0644 |
| task-rule | 300ms | 99/100 | 1 | 0 | 0 | 0.870 | 0.861–0.871 | 51% | 0% | 0.38 | 0.50 | 0.0014 | 0.0421 |
| rule+cascade | 300ms | 67/100 | 20 | 0 | 13 | 0.885 | 0.593–0.923 | 36% | — | 0.63 | 0.61 | — | — |

- rule+cascade 300ms: 84 HTTP 200 log entries for 67 client answers.

## Matched-question latency

Within each policy, this comparison includes only questions answered at both delays. It describes that subset. Rate limits changed which questions were answered, especially for rule+cascade.

| policy | matched n | math n | mean at 0 ms (s) | mean at +300 ms (s) | mean difference (s) |
|---|---|---|---|---|---|
| task-rule | 99 | 24 | 0.358 | 0.496 | +0.137 |
| rule+cascade | 67 | 9 | 0.363 | 0.608 | +0.246 |

## Follow-up at +300 ms

Missing answers were collected in a later session. The combined score uses both sessions. Combined latency is descriptive because session conditions can differ. Follow-up energy and carbon apply to the newly answered subset only. Negative incremental energy means measured power fell below the session's sampled idle baseline. These values are retained as diagnostics.

| policy | answered | new answers (cloud) | combined score | full-cohort score bounds | local share | combined median s | combined mean s | follow-up Wh/req | follow-up gCO2e/req |
|---|---|---|---|---|---|---|---|---|---|
| task-rule | 100/100 | 1 (1) | 0.871 | 0.871–0.871 | 50% | 0.43 | 0.51 | -0.0036 | 0.0825 |
| rule+cascade | 100/100 | 33 (33) | 0.905 | 0.905–0.905 | 24% | 0.77 | 0.90 | -0.0027 | 0.0829 |
