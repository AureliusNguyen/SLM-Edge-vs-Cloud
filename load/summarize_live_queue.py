"""Summarize paired real-provider trace runs and join client outcomes to gateway logs."""
import csv
import json
import math
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "results" / "live_queue"
TRACE = ROOT / "traces" / "poisson-uniform-r2-s1.json"


def summarize(mode):
    prompts = json.loads(TRACE.read_text(encoding="utf-8"))["requests"]
    with (OUTPUT / mode / "requests.csv").open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    raw = (OUTPUT / mode / "gateway.jsonl").read_text(encoding="utf-8").splitlines()
    events = {int(r["request_id"]): r for r in map(json.loads, raw) if r["request_id"]}
    ids = [int(r["id"]) for r in rows]
    if ids != [r["id"] for r in prompts] or set(ids) != events.keys():
        raise ValueError(f"{mode}: trace IDs do not match saved client and gateway records")
    if any(r["task"] != p["task"] or abs(float(r["at"]) - p["at"]) > .0001 for r, p in zip(rows, prompts)):
        raise ValueError(f"{mode}: trace schedule or tasks changed")
    times = sorted(float(r["latency"]) for r in rows)
    ok = sum(not int(r["missed"]) and float(r["score"] or 0) >= .5 for r in rows)
    return {"policy": mode, "submitted": len(rows), "on_time_correct": ok,
            "goodput_fraction": ok / len(rows), "missed": sum(int(r["missed"]) for r in rows),
            "http_429": sum(r["status"] == "429" for r in rows),
            "other_failed": sum(r["status"] not in ("200", "429") for r in rows),
            "spillovers": sum("queue spillover" in e["reason"] for e in events.values()),
            "cloud_attempts": sum((e["tiers_called"] or []).count("cloud") for e in events.values()),
            "p50_s": statistics.median(times), "p95_s": times[math.ceil(.95 * len(times)) - 1],
            "max_dispatch_lag_s": max(float(r["dispatched"]) - float(r["at"]) for r in rows)}


def main():
    metrics = [summarize(m) for m in ("static-cascade", "queue-only")]
    with (OUTPUT / "summary.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(metrics[0]))
        writer.writeheader()
        writer.writerows(metrics)
    lines = ["# Live queue spillover on the original 2 requests/s trace", "",
             "The unchanged 200-request Poisson trace ran at real speed on the RTX 4060 and Groq. "
             "Both runs used the frozen Phi/Gemma task assignment, fitted local tasks and confidence thresholds, "
             "and warmed both models before timing. The static cascade ran first, followed by a 75-second "
             "cooldown and the queue-only cascade. The client measured deadlines from each scheduled arrival, "
             "with 2 s for yes/no, classification and extraction and 10 s for math. "
             "Extraction counts toward goodput at token F1 ≥ 0.5. The p95 includes all attempts, including fast failures.",
             "",
             "| Mode | On-time correct | Deadline misses | HTTP 429 | Other failures | Cloud attempts | Spillovers | p50 s | p95 s |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for r in metrics:
        lines.append(f"| {r['policy']} | {r['on_time_correct']}/{r['submitted']} ({r['goodput_fraction']:.1%}) | "
                     f"{r['missed']} | {r['http_429']} | {r['other_failed']} | {r['cloud_attempts']} | "
                     f"{r['spillovers']} | {r['p50_s']:.3f} | {r['p95_s']:.3f} |")
    if metrics[1]["spillovers"] == 0:
        lines.extend(["", "Queue-only triggered zero spillovers and made the same number of cloud attempts as the static cascade. "
                      "The observed goodput difference therefore provides no evidence of a spillover benefit in these live runs."])
    lines.extend(["", "There was one run per mode, and provider quota state and response times can vary over time. "
                  "A cooldown reduces short-term carryover but cannot equalize the two windows. "
                  "This paired trace is descriptive. Whole-device and provider energy were outside this live test's scope. "
                  "The separate controlled replay provides the scenario-based carbon estimates.", "",
                  "[Summary CSV](summary.csv) · [Static requests](static-cascade/requests.csv) · "
                  "[Queue-only requests](queue-only/requests.csv)"])
    (OUTPUT / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
