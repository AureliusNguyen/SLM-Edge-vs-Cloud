"""Summarize the measured A/B run, preserving its paired prompts and time windows."""
import argparse
import csv
import math
import statistics
from pathlib import Path


def read(path):
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def quantile(values, fraction):
    ordered = sorted(values)
    return ordered[math.ceil(fraction * len(ordered)) - 1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    directory = args.directory
    blocks = read(directory / "blocks.csv")
    requests = read(directory / "requests.csv")
    power = read(directory / "power_samples.csv")
    components = read(directory / "component_power.csv")
    if [block["policy"] for block in blocks] != ["phi", "specialist", "specialist", "phi"]:
        raise ValueError("Expected the complete Phi / specialist / specialist / Phi run")
    by_block = {row["block"]: [r for r in requests if r["block"] == row["block"]] for row in blocks}
    expected = [(r["task"], r["question"]) for r in by_block["1"]]
    for block in blocks:
        rows = by_block[block["block"]]
        if len(rows) != int(block["n"]) or [(r["task"], r["question"]) for r in rows] != expected:
            raise ValueError(f"Prompt or count mismatch in block {block['block']}")
    lines = [
        "# Local A/B measurements on the RTX 4060",
        "",
        "The client sent 48 identical prompts in the same order in each of four serial blocks. "
        "The blocks followed Phi, Phi/Gemma, Phi/Gemma, Phi. Phi handled all tasks in the baseline. "
        "The specialist used Phi for yes/no and math and Gemma for classification and extraction. "
        "The four tasks contributed 12 prompts each. Each block unloaded previous models, warmed its required "
        "models on separate prompts, and verified full GPU residency before and after measurement. "
        "Ollama used a 4,096-token context, a 512-token generation cap, and one parallel slot per model. "
        "Client latency covers the local HTTP request and full answer. The test called Ollama directly. "
        "It measures neither concurrent traffic nor the additional Go gateway path.",
        "",
        "CPU package and GPU board power were sampled nominally every 200 ms using LibreHardwareMonitor and "
        "nvidia-smi. Background applications were running during the experiment. The power figures cover "
        "these two components under those conditions. Incremental energy subtracts the mean of the two "
        "20-second idle windows bracketing each block. The busy window runs from the first request to the last "
        "answer. A separate 20-second recovery window captures the power tail. Percentiles use the nearest rank. "
        "Latency and energy include all attempts, and HTTP failures are counted explicitly.",
        "",
        "| Policy | Requests | HTTP failures | p50 (s) | p95 (s) | Mean idle (W) | Busy incremental (J/request) | With recovery, incremental (J/request) | Busy gross (J/request) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for policy in ("phi", "specialist"):
        selected = [row for row in requests if row["policy"] == policy]
        relevant = [b for b in blocks if b["policy"] == policy]
        latencies = [float(row["latency_s"]) for row in selected]
        idle = statistics.mean(float(b[k]) for b in relevant for k in ("idle_pre_w", "idle_post_w"))
        energies = [sum(float(b[k]) for b in relevant) / len(selected)
                    for k in ("busy_incremental_j", "combined_incremental_j", "busy_j")]
        failed = sum(row["status"] != "200" for row in selected)
        lines.append(f"| {policy} | {len(selected)} | {failed} | {quantile(latencies, .5):.3f} | {quantile(latencies, .95):.3f} | "
                     f"{idle:.2f} | " + " | ".join(f"{value:.2f}" for value in energies) + " |")
    long_phi = [r for r in requests if r["policy"] == "phi" and r["task"] == "classify"
                and (r["done_reason"] == "length" or "token repeat limit" in r["error"])]
    affected = {r["question"] for r in long_phi}
    if affected:
        remaining = {
            policy: [float(r["incremental_j"]) for r in requests if r["policy"] == policy
                     and not (r["task"] == "classify" and r["question"] in affected)]
            for policy in ("phi", "specialist")
        }
        lines.extend(["", f"Phi hit the generation cap or token-repeat limit on {len(long_phi)} attempts "
                      f"covering {len(affected)} unique classification prompts. As a matched sensitivity check, "
                      f"remove those prompts from both policies. The remaining {len(remaining['phi'])} attempts per policy "
                      f"averaged {statistics.mean(remaining['phi']):.2f} J for Phi and "
                      f"{statistics.mean(remaining['specialist']):.2f} J for the specialist above the block idle baselines. "
                      "This check uses individual request windows and excludes between-request and recovery energy. "
                      "The complete block comparisons retain every attempt."])
    lines.extend(["", "## Block checks", "",
                  "| Block | Policy | Idle before (W) | Idle after (W) | Busy time (s) | Gross (J/request) | Incremental (J/request) |",
                  "|---:|---|---:|---:|---:|---:|---:|"])
    for b in blocks:
        lines.append(f"| {b['block']} | {b['policy']} | {float(b['idle_pre_w']):.2f} | "
                     f"{float(b['idle_post_w']):.2f} | {float(b['busy_s']):.2f} | "
                     f"{float(b['busy_j']) / int(b['n']):.2f} | {float(b['busy_incremental_j']) / int(b['n']):.2f} |")
    lines.extend(["", "## Within-pair energy differences", "",
                  "The specialist minus Phi difference is calculated within each neighboring pair of blocks.", "",
                  "| Block pair | Busy gross (J/request) | Busy incremental (J/request) | With recovery, incremental (J/request) |",
                  "|---|---:|---:|---:|"])
    for left, right in ((blocks[0], blocks[1]), (blocks[2], blocks[3])):
        phi, specialist = (left, right) if left["policy"] == "phi" else (right, left)
        differences = [float(specialist[k]) / int(specialist["n"]) - float(phi[k]) / int(phi["n"])
                       for k in ("busy_j", "busy_incremental_j", "combined_incremental_j")]
        lines.append(f"| {left['block']} and {right['block']} | "
                     + " | ".join(f"{value:+.2f}" for value in differences) + " |")
    lines.extend(["", "## Observed component minima during idle windows", "",
                  "These sampled minima are descriptive. Baseline subtraction uses each block's idle averages.", "",
                  "| Block | Policy | CPU package min (W) | GPU board min (W) |",
                  "|---:|---|---:|---:|"])
    for b in blocks:
        windows = [(float(b[f"idle_{phase}_start"]), float(b[f"idle_{phase}_end"]))
                   for phase in ("pre", "post")]
        idle_rows = [r for r in components
                     if any(start <= float(r["epoch"]) <= end for start, end in windows)]
        minima = [min(float(r["watts"]) for r in idle_rows if r["source"] == source)
                  for source in ("lhm", "nvidia")]
        lines.append(f"| {b['block']} | {b['policy']} | {minima[0]:.2f} | {minima[1]:.2f} |")
    lines.extend(["", "## Per-task timings", "",
                  "| Task | Phi p50 (s) | Specialist p50 (s) | Mean paired difference (s) |",
                  "|---|---:|---:|---:|"])
    for task in dict.fromkeys(t for t, _ in expected):
        positions = [i for i, (name, _) in enumerate(expected) if name == task]
        times = {i: [float(by_block[str(i)][j]["latency_s"]) for j in positions] for i in (1, 2, 3, 4)}
        delta = statistics.mean(((a + b) - (c + d)) / 2 for a, b, c, d in zip(times[2], times[3], times[1], times[4]))
        lines.append(f"| {task} | {quantile(times[1]+times[4], .5):.3f} | "
                     f"{quantile(times[2]+times[3], .5):.3f} | {delta:+.3f} |")
    gaps = [float(b["epoch"]) - float(a["epoch"]) for a, b in zip(power, power[1:])
            if float(b["cumulative_j"]) >= float(a["cumulative_j"])]
    if (directory / "server-resume.log").exists():
        lines.extend(["", "The Ollama server was restarted between blocks 2 and 3 after an asynchronous unload "
                      "interrupted the third block's warm-up. The two completed blocks were retained, and "
                      "blocks 3 and 4 resumed in the planned order. The sample-gap statistic excludes the restart."])
    lines.extend(["", f"Power trace: {len(power):,} samples, median gap {statistics.median(gaps):.3f} s, "
                  f"largest gap {max(gaps):.3f} s. These are repeated measurements of the same prompts on one laptop.",
                  "", "[Client timings and outputs](requests.csv) · [Block energy](blocks.csv) · "
                  "[Cumulative power trace](power_samples.csv) · [Component power samples](component_power.csv)"])
    (directory / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
