"""Score original RQ1 replies and held-out replies on the same token-F1 metric."""
import csv
import json
import statistics
from collections import defaultdict

from rq3_specialist import CANDIDATES, MULTI, OUTPUT, aligned_answers, write_csv
import rq3_sim as sim
from specialist_holdout import TAGS

POLICIES = {**MULTI, "always-cloud": "always-cloud"}


def replay(samples, cloud, mapping, rule, thresholds, indices):
    metrics = {}
    for label, policy in POLICIES.items():
        values, cloud_calls = [], 0
        for task in sim.TASKS:
            for i in indices[task]:
                local_score, lp = samples[mapping[task]][task][i]
                route = sim.decide(policy, task, local_score, lp, thresholds[task], rule)
                use_cloud = route in ("cloud", "escalate")
                values.append(cloud[task][i][0] if use_cloud else local_score)
                cloud_calls += use_cloud
        metrics[label] = (statistics.mean(values), cloud_calls / len(values))
    return metrics


def main():
    aligned_answers()
    samples = {}
    for model in (*CANDIDATES, "cloud"):
        tasks = defaultdict(list)
        for row in sim.read(f"{sim.RQ1}/{model}.csv"):
            score = row["score"]
            tasks[row["task"]].append((0.0 if score in ("", "None") else float(score),
                                       float(row["mean_logprob"] or "-inf")))
        samples[model] = tasks
    cloud = samples["cloud"]
    holdout = OUTPUT / "holdout"
    config = json.loads((holdout / "policy.json").read_text(encoding="utf-8"))
    names = {value: key for key, value in TAGS.items()}
    fixed = replay(samples, cloud, {t: names[m] for t, m in config["models"].items()},
                   set(config["local_tasks"]), config["thresholds"],
                   {t: range(100) for t in sim.TASKS})
    folds = []
    for row in sim.read(OUTPUT / "fold_choices.csv"):
        rep, side = int(row["repeat"]), int(row["side"])
        indices = {t: sim.folds(100, seed=1000 * rep + k)[1 - side] for k, t in enumerate(sim.TASKS)}
        metrics = replay(samples, cloud, row, set(row["local_rule"].split("+")),
                         {t: float(row[f"threshold_{t}"]) if row[f"threshold_{t}"] else None for t in sim.TASKS},
                         indices)
        folds.extend({"repeat": rep, "side": side, "policy": label, "score": score, "cloud_share": share}
                     for label, (score, share) in metrics.items())
    write_csv(holdout / "original_metric_folds.csv", folds)
    with (holdout / "policy_answers.csv").open(encoding="utf-8", newline="") as f:
        independent = list(csv.DictReader(f))
    summary = []
    for label, (in_sample, fixed_share) in fixed.items():
        original = [r for r in folds if r["policy"] == label]
        external = [r for r in independent if r["policy"] == label]
        summary.append({"policy": label, "original_crossfit_score": statistics.mean(r["score"] for r in original),
                        "original_crossfit_cloud": statistics.mean(r["cloud_share"] for r in original),
                        "original_frozen_in_sample_score": in_sample, "original_frozen_cloud": fixed_share,
                        "new_frozen_score": statistics.mean(float(r["score"]) for r in external),
                        "new_frozen_cloud": statistics.mean(int(r["cloud_call"]) for r in external)})
    write_csv(holdout / "metric_comparison.csv", summary)


if __name__ == "__main__":
    main()
