"""Paired uncertainty estimates from saved specialist runs, without inference."""
import csv
import math
from collections import Counter

import numpy as np
from scipy.stats import t

from rq3_specialist import MULTI, OUTPUT, write_csv

DEST = OUTPUT / "uncertainty"
SEED = 5890
DRAWS = 20_000


def read(path):
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def row(study, policy, baseline, metric, estimate, low, high, n, p=None):
    return dict(study=study, policy=policy, baseline=baseline, metric=metric,
                difference=estimate, lower_95=low, upper_95=high, n_pairs=n,
                p_two_sided=p)


def cross_validation():
    primary = read(OUTPUT / "fold_scores.csv")
    baselines = read(OUTPUT / "policy_selection_folds.csv")
    results = []

    def compare(policy, baseline, metric, scenario):
        local = {(r["repeat"], r["side"]): float(r[metric]) for r in primary
                 if (r["model"], r["policy"], r["cloud_energy"]) == ("specialist", policy, scenario)}
        single = {(r["repeat"], r["side"]): float(r[metric]) for r in baselines
                  if (r["model"], r["policy"], r["cloud_energy"]) ==
                  ("policy-selected-single", baseline, scenario)}
        expected = {(str(r), str(s)) for r in range(50) for s in range(2)}
        if local.keys() != expected or single.keys() != expected:
            raise ValueError(f"Mismatched CV folds for {policy} and {baseline}")
        values = np.array([local[key] - single[key] for key in sorted(expected)])
        n = len(values)
        mean = float(values.mean())
        se = math.sqrt((1 / n + 1) * float(values.var(ddof=1)))  # 200 test / 200 train
        half = float(t.ppf(.975, n - 1)) * se
        p = float(2 * t.sf(abs(mean / se), n - 1)) if se else None
        return row("corrected-repeated-2-fold", policy, baseline, metric, mean,
                   mean - half, mean + half, n, p)

    for policy, baseline in MULTI.items():
        for metric in ("accuracy", "cloud_calls_per_req", "gco2"):
            results.append(compare(policy, baseline, metric, "low"))
    results.append(compare("multi-cascade", "fit-rule", "gco2", "upper"))
    return results


def holdout():
    rows = read(OUTPUT / "holdout/policy_answers.csv")
    comparisons = [("multi-cascade", "always-cloud"), ("multi-cascade", "multi-local"),
                   ("multi-rule+cascade", "multi-fit-rule")]
    singles = OUTPUT / "holdout/single_model_policy_answers.csv"
    if singles.is_file():
        rows.extend(read(singles))
        comparisons.extend([("multi-local", "phi-only"), ("multi-local", "gemma-only")])
    rng = np.random.default_rng(SEED)
    indexed = {(r["policy"], r["id"]): r for r in rows}
    if len(indexed) != len(rows):
        raise ValueError("Duplicate held-out policy/prompt rows")
    tasks = {r["id"]: r["task"] for r in rows}
    if len(tasks) != 200 or set(Counter(tasks.values()).values()) != {50}:
        raise ValueError("Expected four task strata of 50 paired prompts each")
    strata = [[i for i in sorted(tasks) if tasks[i] == task] for task in sorted(set(tasks.values()))]
    # Draw prompt indices once per task, shared by both policies and by all comparisons.
    draws = [rng.integers(0, len(ids), (DRAWS, len(ids))) for ids in strata]
    results = []
    for policy, baseline in comparisons:
        for metric in ("score", "cloud_call"):
            values = [np.array([float(indexed[policy, i][metric]) - float(indexed[baseline, i][metric])
                                for i in ids]) for ids in strata]
            resamples = np.mean([v[idx].mean(axis=1) for v, idx in zip(values, draws)], axis=0)
            lo, hi = np.quantile(resamples, (.025, .975))
            results.append(row("stratified-paired-bootstrap", policy, baseline, metric,
                               float(np.mean(values)), float(lo), float(hi), len(tasks)))
    return results


def main():
    DEST.mkdir(exist_ok=True)
    write_csv(DEST / "comparison_intervals.csv", cross_validation() + holdout())


if __name__ == "__main__":
    main()
