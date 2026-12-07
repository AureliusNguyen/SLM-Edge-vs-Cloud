# Plot deadline-miss rate against offered request rate: one panel per arrival pattern and
# task mix, one line per policy. Points are the mean over seeds, bars the lowest and highest seed.
#
#   python3 load/plot.py      # writes load/results/miss_rate.png
import collections
import csv
import glob
import os
import statistics

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from run import POLICIES, RESULTS

OUT = os.path.join(RESULTS, "miss_rate.png")
ARRIVAL_NAMES = {"poisson": "Poisson process (exponential gaps)"}


def miss_rate_per_seed(policy):
    """{(arrivals, mix, rate): [miss rate of each seed]}"""
    per_seed = collections.defaultdict(list)
    for path in glob.glob(os.path.join(RESULTS, policy, "*.csv")):
        with open(path, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        missed = [int(r["missed"]) for r in rows]
        first = rows[0]
        per_seed[(first["arrivals"], first["mix"], float(first["rate"]))].append(sum(missed) / len(missed))
    return per_seed


def panels():
    """{(arrivals, mix): {policy: [(rate, mean, lowest, highest)]}}"""
    result = collections.defaultdict(dict)
    for policy in POLICIES:
        points = collections.defaultdict(list)
        for (arrivals, mix, rate), rates in sorted(miss_rate_per_seed(policy).items()):
            points[(arrivals, mix)].append((rate, statistics.mean(rates), min(rates), max(rates)))
        for panel, line in points.items():
            result[panel][policy] = line
    return result


def main():
    data = panels()
    if not data:
        raise SystemExit(f"no results under {RESULTS}")
    fig, axes = plt.subplots(1, len(data), figsize=(4.8 * len(data), 3.8), sharey=True, squeeze=False)
    for ax, ((arrivals, mix), policies) in zip(axes[0], sorted(data.items())):
        for policy, line in sorted(policies.items()):
            rates, means, lows, highs = zip(*line)
            spread = [[m - lo for m, lo in zip(means, lows)], [hi - m for m, hi in zip(means, highs)]]
            ax.errorbar(rates, means, yerr=spread, marker="o", capsize=3, label=policy)
        ax.set_title(f"{ARRIVAL_NAMES.get(arrivals, arrivals + ' arrivals')}, {mix} mix", fontsize=10)
        ax.set_xlabel("offered rate (requests/s)")
        ax.grid(alpha=0.3)
    axes[0][0].set_ylabel("deadline-miss rate")
    axes[0][0].set_ylim(-0.02, 1.02)
    axes[0][-1].legend()
    fig.tight_layout()
    fig.savefig(OUT, dpi=150)
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
