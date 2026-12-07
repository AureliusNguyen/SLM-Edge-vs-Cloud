# Compare the original always-local load test with the rerun after the gateway's 512-token cap
# on local answers, next to the original task-rule run (not rerun: its local answers are short): deadline-miss rate and p95 latency per offered rate (seed 1, Poisson arrivals,
# uniform task mix). Also prints the table used in the report.
#
#   python3 load/plot_cap512.py      # writes load/results/always_local_cap512.png
import csv
import glob
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

RESULTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")
OUT = os.path.join(RESULTS, "always_local_cap512.png")
RUNS = {"always-local, no cap": "always-local", "always-local, 512-token cap": "always-local-cap512",
        "task-rule (original run)": "task-rule"}


def nearest_rank(values, q):
    values = sorted(values)
    return values[max(0, -(-len(values) * q // 100) - 1)]


def summarize(folder):
    """{rate: (miss rate, p95 latency s, on-time correct, answers cut off)}"""
    out = {}
    for path in glob.glob(os.path.join(RESULTS, folder, "poisson-uniform-r*-s1.csv")):
        with open(path, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        rate = float(rows[0]["rate"])
        missed = [r["missed"] == "1" for r in rows]
        latency = [float(r["latency"]) for r in rows]
        on_time_correct = sum(not m and r["verdict"] == "right" for m, r in zip(missed, rows))
        cut = sum(r.get("cut_off") == "1" for r in rows)
        out[rate] = (sum(missed) / len(rows), nearest_rank(latency, 95), on_time_correct, cut)
    return dict(sorted(out.items()))


def main():
    data = {label: summarize(folder) for label, folder in RUNS.items()}
    print("rate | " + " | ".join(f"{label}: miss, p95 s, on-time correct, cut off" for label in data))
    for rate in next(iter(data.values())):
        cells = [f"{d[rate][0]:.1%}, {d[rate][1]:.2f}, {d[rate][2]}, {d[rate][3]}" for d in data.values()]
        print(f"{rate:g} | " + " | ".join(cells))

    plt.rcParams.update({"font.size": 9})
    fig, (left, right) = plt.subplots(1, 2, figsize=(4.8, 2.8))
    styles = {"always-local, no cap": dict(color="#9aa0a6", marker="s"),
              "always-local, 512-token cap": dict(color="#1a73e8", marker="o"),
              "task-rule (original run)": dict(color="#e8710a", marker="^", linestyle="--")}
    for label, points in data.items():
        rates = list(points)
        left.plot(rates, [100 * points[r][0] for r in rates], label=label, **styles[label])
        right.plot(rates, [points[r][1] for r in rates], label=label, **styles[label])
    left.set(xlabel="offered rate (requests/s)", ylabel="deadline misses (%)")
    right.set(xlabel="offered rate (requests/s)", ylabel="p95 latency (s)")
    for ax in (left, right):
        ax.set_xticks([0.2, 0.5, 1, 2])
        ax.grid(alpha=0.3)
    handles, labels = left.get_legend_handles_labels()
    fig.legend(handles, labels, loc="upper center", ncol=3, fontsize=7, frameon=False)
    fig.tight_layout(rect=(0, 0, 1, 0.9))
    fig.savefig(OUT, dpi=200)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
