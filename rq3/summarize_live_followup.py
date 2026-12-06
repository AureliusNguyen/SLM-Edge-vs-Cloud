"""Summarize real-provider quota ablations and the instrumented serial comparison."""
import csv
import json
import math
import re
import statistics
from pathlib import Path

from rq3_specialist import OUTPUT, write_csv

ROOT = Path(__file__).resolve().parents[1]
LOAD = ROOT / "load/results"
SERIAL = OUTPUT / "live_end_to_end"


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def events(folder):
    data = list(map(json.loads, (folder / "gateway.jsonl").read_text(encoding="utf-8").splitlines()))
    identified = [r for r in data if r["request_id"]]
    rows = {r["request_id"]: r for r in identified}
    if len(rows) != len(identified):
        raise ValueError(f"Duplicate requests in {folder}")
    return rows


def summarize_load():
    configurations = {
        "static-cascade": LOAD / "live_queue", "queue-only": LOAD / "live_queue",
        "429-only": LOAD / "live_quota", "queue+429": LOAD / "live_quota",
    }
    summary = []
    for mode, parent in configurations.items():
        folder = parent / mode
        logs = events(folder)
        requests = read_csv(folder / "requests.csv")
        if len(requests) != 200 or {r["id"] for r in requests} != logs.keys():
            raise ValueError(f"{mode}: expected the original 200 request IDs")
        for row in requests:
            log = logs[row["id"]]
            if str(log["status"]) != row["status"]:
                raise ValueError(f"{mode}: client and gateway status disagree for {row['id']}")
        statuses = [r["status"] for r in requests]
        good = lambda row: not int(row["missed"]) and float(row["score"] or 0) >= .5
        fallback = lambda row: "quota fallback" in logs[row["id"]]["reason"]
        actual_429 = sum("cloud" in (r["tiers_called"] or []) and
                         (r["status"] == 429 or "quota fallback" in r["reason"]) for r in logs.values())
        times = sorted(float(r["latency"]) for r in requests)
        summary.append({"mode": mode, "n": len(requests), "on_time_correct": sum(map(good, requests)),
                        "deadline_miss": sum(int(r["missed"]) for r in requests),
                        "final_429": statuses.count("429"), "provider_429": actual_429,
                        "cloud_attempts": sum((r["tiers_called"] or []).count("cloud") for r in logs.values()),
                        "local_fallbacks": sum(map(fallback, requests)),
                        "on_time_correct_fallbacks": sum(fallback(r) and good(r) for r in requests),
                        "spillovers": sum("queue spillover" in r["reason"] for r in logs.values()),
                        "p95_s": times[math.ceil(.95 * len(times)) - 1],
                        "max_dispatch_lag_s": max(float(r["dispatched"]) - float(r["at"]) for r in requests)})
    write_csv(LOAD / "live_quota/comparison.csv", summary)
    return summary


def summarize_serial():
    expected = json.loads((SERIAL / "prompt_ids.json").read_text(encoding="utf-8"))
    summary = []
    for mode in ("phi-local", "multi-local", "multi-cascade"):
        folder = SERIAL / mode
        logs = events(folder)
        requests = read_csv(folder / "requests.csv")
        if [r["id"] for r in requests] != expected or set(expected) != logs.keys():
            raise ValueError(f"{mode}: incomplete or mismatched client and power logs")
        for row in requests:
            if str(logs[row["id"]]["status"]) != row["status"]:
                raise ValueError(f"{mode}: client and gateway status disagree for {row['id']}")
        if any(row["status"] == "400" for row in requests):
            raise ValueError(f"{mode}: request-schema errors invalidate the instrumented run")
        energy = [r["energy_j"] for r in logs.values()]
        if any(value is None for value in energy):
            raise ValueError(f"{mode}: gateway power samples missing")
        state = json.loads((folder / "residency.json").read_text(encoding="utf-8"))
        expected_models = {"phi3.5:latest"} if mode == "phi-local" else {"phi3.5:latest", "gemma2:2b"}
        for snap in state.values():
            if ({m["name"] for m in snap["models"]} != expected_models
                    or snap["ollama_ps"].count("100% GPU") != len(expected_models)):
                raise ValueError(f"{mode}: GPU residency mismatch")
        times = sorted(float(r["latency_s"]) for r in requests)
        accepted = sum(r["status"] == 200 and r["tier"] == "cloud" for r in logs.values())
        idle = (folder / "server.log").read_text(encoding="utf-8")
        idle = float(re.search(r"idle power ([0-9.]+) W", idle)[1])
        summary.append({"mode": mode, "n": len(requests), "score": statistics.mean(float(r["score"]) for r in requests),
                        "http_failures": sum(r["status"] != "200" for r in requests),
                        "cloud_attempts": sum((r["tiers_called"] or []).count("cloud") for r in logs.values()),
                        "cloud_accepted": accepted, "p50_s": statistics.median(times),
                        "p95_s": times[math.ceil(.95 * len(times)) - 1], "idle_w": idle,
                        "mean_edge_j": statistics.mean(energy), "median_edge_j": statistics.median(energy),
                        "negative_edge_samples": sum(value < 0 for value in energy),
                        "modelled_gco2e": statistics.mean(energy) * 420 / 3_600_000 + .084 * accepted / len(requests)})
    write_csv(SERIAL / "summary.csv", summary)
    text = ["# Instrumented serial gateway comparison", "",
            "The three policies ran the same 100 new prompts in the same order, with 25 prompts per task. "
            "Normalized matches against the original RQ1 prompts, archived load traces, and earlier 200-prompt holdout "
            "were excluded. Routing rules and confidence thresholds were frozen before collecting answers. "
            "Phi-only and multi-local forced the mapped local model. Multi-cascade used the unforced live gateway with Groq.",
            "",
            "The gateway sampled CPU-package and GPU-board power using LibreHardwareMonitor and nvidia-smi "
            "and measured each mode's 30-second idle baseline after warm-up. Client latency includes the complete "
            "HTTP response. Calls were serial with a 350 ms gap and a 512-token cap. "
            "Reported edge energy is the signed above-idle request-window integral. It excludes between-call "
            "and post-request energy. The combined carbon estimate uses 420 g/kWh at the edge and 0.084 g per successful "
            "cloud response, from the 0.24 Wh low-cloud scenario. It excludes cloud generation energy for rejected calls.",
            "",
            "| Policy | Score | Failures | Cloud attempts / successes | p50 / p95 (s) | Idle (W) | Mean edge energy (J) | Estimated operational gCO₂e / attempt |",
            "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for row in summary:
        text.append(f"| {row['mode']} | {row['score']:.4f} | {row['http_failures']} | "
                    f"{row['cloud_attempts']} / {row['cloud_accepted']} | {row['p50_s']:.3f} / {row['p95_s']:.3f} | "
                    f"{row['idle_w']:.1f} | {row['mean_edge_j']:.2f} | {row['modelled_gco2e']:.5f} |")
    text.extend(["", "Scores use token F1 for extraction and exact task correctness for other tasks; failed attempts "
                 "score zero. The policies were run once, sequentially, with separate idle baselines. Short responses can "
                 "be shorter than the nominal 200 ms sampling interval. Signed negative readings are retained as measurement "
                 "noise around the baseline. The source CSV reports their counts. The excluded cascade pilot "
                 "sent an Ollama-only keep-alive field, which Groq rejected. The reported cascade is a complete "
                 "rerun on the same 100 prompts after removing that field.", "",
                 "[Summary](summary.csv) · [Prompt sources and IDs](questions.json) · "
                 "[Phi-only](phi-local/requests.csv) · [Multi-local](multi-local/requests.csv) · "
                 "[Multi-cascade](multi-cascade/requests.csv)"])
    (SERIAL / "README.md").write_text("\n".join(text) + "\n", encoding="utf-8")
    return summary


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("experiment", choices=("load", "serial"))
    args = parser.parse_args()
    if args.experiment == "load":
        summarize_load()
    else:
        summarize_serial()
