"""Summarize the live injected-delay runs (gateway -cloud-delay, -power lhm,nvidia).

Each run: rq1_eval.py --all -n 25 through the gateway (Llama 3.2 3B on the GPU, Groq cloud),
one policy and one cloud delay. Reads rq3/results/delay/live_<run>.csv (answers, client time)
and gateway_<run>.jsonl (route, measured device energy). Retried 429 answers are dropped from
the gateway log; only the request that answered counts.

    python rq3/delay_summary.py
"""
import csv
import json
import os
import statistics
from collections import Counter
from pathlib import Path

from delay_fill import answered

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results", "delay")
EXPECTED = 100


def score(row):
    return float(row["score"]) if row["score"] not in ("", "None") else 0.0


def read_answers(path):
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    keys = {(r["task"], r["question"]) for r in rows}
    if len(keys) != len(rows) or len(keys) > EXPECTED:
        raise ValueError(f"{path}: invalid sample size or duplicate questions")
    return rows


def read_success_log(path):
    with open(path, encoding="utf-8") as f:
        return [entry for entry in map(json.loads, f) if entry["status"] == 200]


def tally(rows):
    return Counter((r["task"], r["tier"]) for r in rows)


def main():
    lines = ["# Live runs with an injected cloud delay", "",
             "Gateway on the GPU laptop (Llama 3.2 3B local, gpt-oss-120b on Groq over Wi-Fi), 25 questions per task, "
             "`-cloud-delay` added to every cloud call. Score uses F1 for extract and exact correctness for the other tasks. "
             "Latency and score are conditional on receiving an answer. The full-cohort score bounds assign each missing answer a score of 0 or 1. "
             "Device energy is above idle (LibreHardwareMonitor + nvidia-smi), and carbon includes an estimated 0.24 Wh per cloud call. "
             "Gateway metrics are suppressed when successful log entries and client answers cannot be reconciled by count and task/tier totals.", "",
             "| policy | cloud delay | answered | 429 | other failure | no CSV row | observed score | full-cohort score bounds | answered locally | escalated | median s | mean s | device Wh/req | gCO2e/req |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    runs = {}
    unmatched = []
    root = Path(HERE)
    for path in sorted(root.glob("live_*.csv"), key=lambda p: ("300" in p.name, "cascade" in p.name)):
        run = path.stem[5:]
        rows = read_answers(path)
        absent = EXPECTED - len(rows)
        failed = sum(r["reason"].startswith("429") for r in rows)
        rows = [r for r in rows if answered(r)]
        other = EXPECTED - len(rows) - failed - absent
        ok = read_success_log(root / f"gateway_{run}.jsonl")
        policy, delay = run.rsplit("_", 1)
        runs[policy, delay] = {(r["task"], r["question"]): r for r in rows}
        total = sum(map(score, rows))
        secs = [float(r["seconds"]) for r in rows]
        local = f'{sum(r["tier"] == "local" for r in rows) / len(rows):.0%}' if rows else "—"
        matched = tally(ok) == tally(rows)
        if not matched:
            unmatched.append(f"- {policy.replace('_', '+')} {delay}: {len(ok)} HTTP 200 log entries for {len(rows)} client answers.")
        esc = f'{sum(len(e["tiers_called"] or []) == 2 for e in ok) / len(ok):.0%}' if matched and ok else "—"
        wh = g = "—"
        if matched and ok and all(e["energy_j"] is not None and e["gco2e_measured"] is not None for e in ok):
            wh = f'{statistics.mean(e["energy_j"] for e in ok) / 3600:.4f}'
            g = f'{statistics.mean(e["gco2e_measured"] for e in ok):.4f}'
        upper = (total + EXPECTED - len(rows)) / EXPECTED
        observed = f"{total / len(rows):.3f}" if rows else "—"
        latency = f"{statistics.median(secs):.2f} | {statistics.mean(secs):.2f}" if secs else "— | —"
        lines.append(f"| {policy.replace('_', '+')} | {delay} | {len(rows)}/{EXPECTED} | {failed} | {other} | {absent} | {observed} | "
                     f"{total / EXPECTED:.3f}–{upper:.3f} | {local} | {esc} | {latency} | {wh} | {g} |")
    if unmatched:
        lines.extend(["", *unmatched])
    lines.extend(["", "## Matched-question latency", "",
                  "Within each policy, this comparison includes only questions answered at both delays. "
                  "It describes that subset. Rate limits changed which questions were answered, especially for rule+cascade.", "",
                  "| policy | matched n | math n | mean at 0 ms (s) | mean at +300 ms (s) | mean difference (s) |",
                  "|---|---|---|---|---|---|"])
    for policy in ("task-rule", "rule_cascade"):
        baseline = runs.get((policy, "0ms"), {})
        delayed = runs.get((policy, "300ms"), {})
        shared = baseline.keys() & delayed.keys()
        if not shared:
            continue
        before = statistics.mean(float(baseline[key]["seconds"]) for key in shared)
        after = statistics.mean(float(delayed[key]["seconds"]) for key in shared)
        math = sum(task == "math" for task, _ in shared)
        lines.append(f"| {policy.replace('_', '+')} | {len(shared)} | {math} | {before:.3f} | {after:.3f} | {after - before:+.3f} |")
    followup = root / "followup"
    if followup.is_dir():
        lines.extend(["", "## Follow-up at +300 ms", "",
                      "Missing answers were collected in a later session. The combined score uses both sessions. "
                      "Combined latency is descriptive because session conditions can differ. "
                      "Follow-up energy and carbon apply to the newly answered subset only. "
                      "Negative incremental energy means measured power fell below the session's sampled idle baseline. "
                      "These values are retained as diagnostics.", "",
                      "| policy | answered | new answers (cloud) | combined score | full-cohort score bounds | local share | combined median s | combined mean s | follow-up Wh/req | follow-up gCO2e/req |",
                      "|---|---|---|---|---|---|---|---|---|---|"])
        for policy in ("task-rule", "rule_cascade"):
            run = f"{policy}_300ms"
            path = followup / f"live_{run}.csv"
            if not path.exists():
                continue
            rows = [r for r in read_answers(path) if answered(r)]
            original = runs[policy, "300ms"]
            combined = {(r["task"], r["question"]): r for r in rows}
            if any(combined.get(key) != row for key, row in original.items()):
                raise ValueError(f"{run}: follow-up changed existing answers")
            new = [row for key, row in combined.items() if key not in original]
            log_path = followup / f"gateway_{run}.jsonl"
            ok = read_success_log(log_path) if log_path.exists() else []
            wh = g = "—"
            if ok and tally(ok) == tally(new) and all(
                e["energy_j"] is not None and e["gco2e_measured"] is not None for e in ok
            ):
                wh = f'{statistics.mean(e["energy_j"] for e in ok) / 3600:.4f}'
                g = f'{statistics.mean(e["gco2e_measured"] for e in ok):.4f}'
            n = len(rows)
            total = sum(map(score, rows))
            secs = [float(r["seconds"]) for r in rows]
            local = sum(r["tier"] == "local" for r in rows) / n
            new_cloud = sum(r["tier"] == "cloud" for r in new)
            lines.append(f"| {policy.replace('_', '+')} | {n}/{EXPECTED} | {len(new)} ({new_cloud}) | {total / n:.3f} | "
                         f"{total / EXPECTED:.3f}–{(total + EXPECTED - n) / EXPECTED:.3f} | {local:.0%} | "
                         f"{statistics.median(secs):.2f} | {statistics.mean(secs):.2f} | {wh} | {g} |")
    out = os.path.join(HERE, "delay_summary.md")
    open(out, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
