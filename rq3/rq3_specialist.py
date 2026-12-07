"""Evaluate two-SLM specialist routing using RQ3's paired folds and cost model."""
import csv
import itertools
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from types import SimpleNamespace

import rq3_sim as sim

CANDIDATES = ("llama", "qwen_nothink", "phi35", "gemma2")
MULTI = {"multi-local": "always-local", "multi-fit-rule": "fit-rule",
         "multi-cascade": "cascade", "multi-rule+cascade": "fit-rule+cascade"}
SINGLE = ("always-local", "task-rule", "fit-rule", "cascade", "rule+cascade", "fit-rule+cascade")
OUTPUT = Path(__file__).resolve().parent / "results_specialist"


def aligned_answers():
    root = Path(sim.RQ1)
    judge = sim.read(root / "judge" / "judge_gptoss.csv")
    expected = None
    answers = {}
    for model in ("cloud", *CANDIDATES):
        rows = sim.read(root / f"{model}.csv")
        keys = [(row["task"], row["question"], row["gold"]) for row in rows]
        if len(set(keys)) != 400 or Counter(row["task"] for row in rows) != dict.fromkeys(sim.TASKS, 100):
            raise ValueError(f"{model}: expected 100 unique prompts per task")
        if expected is not None and keys != expected:
            raise ValueError(f"{model}: questions or references differ from the cloud run")
        expected = keys
        extract = [row["question"] for row in rows if row["task"] == "extract"]
        if extract != [row["question"] for row in judge if row["run"] == model]:
            raise ValueError(f"{model}: extract judge rows are out of order")
        answers[model] = sim.load_rq1(model)
    return answers


def select(answers, train):
    accuracy = {
        model: {task: statistics.mean(answers[model][task][i][0] for i in train[task])
                for task in sim.TASKS}
        for model in CANDIDATES
    }
    pairs = itertools.combinations(CANDIDATES, 2)
    pair = max(pairs, key=lambda p: sum(max(accuracy[m][t] for m in p) for t in sim.TASKS))
    specialist = {t: max(pair, key=lambda m: accuracy[m][t]) for t in sim.TASKS}
    best_single = max(CANDIDATES, key=lambda m: sum(accuracy[m].values()))
    return pair, specialist, best_single


def fit(local, cloud, train):
    thresholds = {
        t: sim.pick_threshold([local[t][i] for i in train[t]], [cloud[t][i] for i in train[t]], .02)
        for t in sim.TASKS
    }
    thresholds["_rule"] = sim.fit_rule(local, cloud, train)
    return thresholds


def evaluate(prices=None):
    answers = aligned_answers()
    cloud = answers["cloud"]
    local_cost = {model: sim.load_local_cost(model, "gpu") for model in CANDIDATES}
    cloud_cost = sim.load_cloud_cost("wifi")
    prices = prices or sim.Prices(SimpleNamespace(ci_edge=420, ci_dc=350, cloud_wh=.24,
                                                  cloud_wh_per_1k_tokens=83.1, price_in=.15, price_out=.6))
    scores, assignments = [], []
    for rep in range(50):
        splits = {t: sim.folds(len(cloud[t]), seed=1000 * rep + k) for k, t in enumerate(sim.TASKS)}
        for side in (0, 1):
            train = {t: splits[t][side] for t in sim.TASKS}
            test = {t: splits[t][1 - side] for t in sim.TASKS}
            pair, specialist, best_single = select(answers, train)
            local = {t: answers[m][t] for t, m in specialist.items()}
            costs = {t: local_cost[m][t] for t, m in specialist.items()}
            fitted = fit(local, cloud, train)
            assignments.append({"repeat": rep, "side": side, "pair": "+".join(pair),
                                "best_single": best_single, **specialist,
                                "local_rule": "+".join(t for t in sim.TASKS if t in fitted["_rule"]),
                                **{f"threshold_{t}": fitted[t] for t in sim.TASKS}})
            configs = [("specialist", MULTI, local, costs, fitted)]
            for model in CANDIDATES:
                configs.append((model, dict(zip(SINGLE, SINGLE)), answers[model], local_cost[model],
                                fit(answers[model], cloud, train)))
            configs.extend([
                ("selected-single", {"always-local": "always-local"}, answers[best_single], local_cost[best_single], {}),
                ("cloud", {"always-cloud": "always-cloud"}, local, costs, {}),
            ])
            for group, policies, questions, local_costs, thresholds in configs:
                for label, policy in policies.items():
                    for scenario, upper in (("low", False), ("upper", True)):
                        total, _ = sim.run_policy(policy, questions, cloud, local_costs, cloud_cost,
                                                  prices, upper, thresholds, test)
                        scores.append({"repeat": rep, "side": side, "model": group, "policy": label,
                                       "cloud_energy": scenario, **sim.summarize(total)})
    return scores, assignments


def aggregate(scores):
    groups = defaultdict(list)
    for row in scores:
        groups[row["model"], row["policy"], row["cloud_energy"]].append(row)
    metrics = ("accuracy", "cloud_calls_per_req", "gco2", "latency_s")
    return [
        {"model": key[0], "policy": key[1], "cloud_energy": key[2],
         **{metric: statistics.mean(row[metric] for row in rows) for metric in metrics},
         "accuracy_fold_sd": statistics.pstdev(row["accuracy"] for row in rows)}
        for key, rows in groups.items()
    ]


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def frontier(rows, metric):
    result = []
    best = -1
    for row in sorted(rows, key=lambda r: (r[metric], -r["accuracy"])):
        if row["accuracy"] > best:
            result.append(row)
            best = row["accuracy"]
    return result


def plot(rows, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, 3, figsize=(13, 4.5), sharey=True, layout="constrained")
    cases = (("low", "gco2", "Carbon · low cloud estimate", "Estimated gCO₂e/request"),
             ("upper", "gco2", "Carbon · upper cloud estimate", "Estimated gCO₂e/request"),
             ("low", "latency_s", "Latency", "Modelled seconds/request"))
    for ax, (scenario, metric, title, xlabel) in zip(axes, cases):
        chosen = [r for r in rows if r["cloud_energy"] == scenario and r["model"] != "selected-single"]
        single = [r for r in chosen if r["model"] != "specialist"]
        multi = [r for r in chosen if r["model"] == "specialist"]
        ax.scatter([r[metric] for r in single], [r["accuracy"] for r in single],
                   s=22, color="#718096", alpha=.7, label="Single model / cloud")
        ax.scatter([r[metric] for r in multi], [r["accuracy"] for r in multi],
                   s=48, marker="D", color="#13795b", zorder=3, label="Two-SLM router")
        for points, color, style, label in (
            (single, "#718096", "--", "Single-model frontier"),
            (chosen, "#13795b", "-", "Combined frontier"),
        ):
            front = frontier(points, metric)
            ax.plot([r[metric] for r in front], [r["accuracy"] for r in front],
                    color=color, linestyle=style, linewidth=1.3, alpha=.8, label=label)
        for i, r in enumerate(multi, 1):
            ax.annotate(str(i), (r[metric], r["accuracy"]), xytext=(5, 5),
                        textcoords="offset points", color="#075541", fontsize=9)
        ax.set(title=title, xlabel=xlabel)
        ax.grid(alpha=.18)
    axes[0].set_ylabel("Held-out accuracy")
    axes[0].legend(loc="lower right", fontsize=8)
    fig.suptitle("Two-model task specialists · repeated held-out replay")
    fig.supxlabel("1  Multi-local     2  Multi-fit-rule     3  Multi-cascade     4  Multi-rule+cascade", fontsize=10)
    fig.savefig(path, dpi=180)
    plt.close(fig)


def main():
    scores, assignments = evaluate()
    averages = aggregate(scores)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    write_csv(OUTPUT / "fold_scores.csv", scores)
    write_csv(OUTPUT / "fold_choices.csv", assignments)
    write_csv(OUTPUT / "policy_averages.csv", averages)
    plot(averages, OUTPUT / "specialist_frontier.png")


if __name__ == "__main__":
    main()
