"""Measure paired Phi-only and Phi/Gemma local inference blocks on one GPU."""
import argparse
import csv
import json
import random
import statistics
import sys
import time
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "rq2"))
from rq2_measure import PowerLog, make_sources
from check_dual_residency import MODELS, ev, request, snapshot

PHI = "phi3.5:latest"
SPECIALIST = {task: model for model, tasks in MODELS.items() for task in tasks}
CONTEXT = 4096
MAX_TOKENS = 512
BLOCK_ORDER = ("phi", "specialist", "specialist", "phi")


class RecordedSource:
    def __init__(self, source, samples):
        self.source, self.samples, self.name = source, samples, source.name
        if hasattr(source, "proc"):
            self.proc = source.proc

    def watts(self):
        watts = self.source.watts()
        if watts is None:
            raise RuntimeError(f"No power reading from {self.name}")
        self.samples.append({"source": self.name, "epoch": time.time(), "watts": watts})
        return watts


def infer(host, model, task, prompt):
    return request(host, "/api/chat", {
        "model": model, "messages": ev.messages(task, prompt), "stream": False,
        "keep_alive": "30m",
        "options": {"num_ctx": CONTEXT, "num_predict": MAX_TOKENS, "temperature": 0, "seed": 5890},
    })


def residency(host, wanted):
    state = snapshot(host)
    models = state["models"]
    if ({model["name"] for model in models} != set(wanted)
            or state["ollama_ps"].count("100% GPU") != len(wanted)
            or any(model["context_length"] != CONTEXT for model in models)):
        raise RuntimeError(f"Unexpected residency: {state['ollama_ps']}")
    return state


def joules(power, start, end):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        value = power.energy(start, end)
        if value is not None:
            return value
        time.sleep(power.interval)
    raise RuntimeError("Power readings did not cover the measurement window")


def idle_window(power, seconds):
    start = time.time()
    time.sleep(seconds)
    end = time.time()
    return start, end, joules(power, start, end) / (end - start)


def append_rows(path, rows):
    if not rows:
        return
    with path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        if f.tell() == 0:
            writer.writeheader()
        writer.writerows(rows)


def run_block(args, power, samples, warmups, block, policy):
    models = dict.fromkeys(ev.TASKS, PHI) if policy == "phi" else SPECIALIST
    wanted = set(models.values())
    for model in request(args.host, "/api/ps")["models"]:
        request(args.host, "/api/chat", {"model": model["name"], "messages": [], "keep_alive": 0})
    deadline = time.monotonic() + 15
    while request(args.host, "/api/ps")["models"]:
        if time.monotonic() >= deadline:
            raise RuntimeError("Ollama did not finish unloading the previous block")
        time.sleep(.25)
    for task, _, prompt, _ in warmups:
        infer(args.host, models[task], task, prompt)
    before = residency(args.host, wanted)
    time.sleep(20)
    pre_start, pre_end, idle_pre = idle_window(power, 20)
    print(f"Block {block} {policy}: {idle_pre:.2f} W idle, starting {len(samples)} requests", flush=True)
    rows = []
    busy_start = time.time()
    for position, (task, question, prompt, gold) in enumerate(samples, 1):
        start = time.time()
        status, error = 200, ""
        try:
            reply = infer(args.host, models[task], task, prompt)
        except urllib.error.HTTPError as exc:
            status, error = exc.code, exc.read().decode("utf-8", errors="replace").strip()
            reply = {}
        end = time.time()
        answer = reply.get("message", {}).get("content", "").strip()
        score, verdict = ev.verdict(task, answer, gold)
        rows.append({"block": block, "policy": policy, "position": position, "task": task,
                     "model": models[task], "start": start, "end": end, "latency_s": end - start,
                     "load_ms": reply["load_duration"] / 1e6 if reply else None, "prompt_tokens": reply.get("prompt_eval_count"),
                     "output_tokens": reply.get("eval_count"), "done_reason": reply.get("done_reason"),
                     "score": score, "verdict": verdict, "status": status, "error": error,
                     "question": question, "answer": answer})
        if position % 12 == 0:
            print(f"Block {block} {policy}: {position}/{len(samples)}", flush=True)
    busy_end = rows[-1]["end"]
    time.sleep(20)
    recovery_end = time.time()
    post_start, post_end, idle_post = idle_window(power, 20)
    after = residency(args.host, wanted)
    busy_j = joules(power, busy_start, busy_end)
    recovery_j = joules(power, busy_end, recovery_end)
    idle = (idle_pre + idle_post) / 2
    for row in rows:
        row["gross_j"] = joules(power, row["start"], row["end"])
        row["incremental_j"] = row["gross_j"] - idle * row["latency_s"]
    summary = {"block": block, "policy": policy, "n": len(rows),
               "idle_pre_w": idle_pre, "idle_post_w": idle_post,
               "busy_s": busy_end - busy_start, "busy_j": busy_j,
               "busy_incremental_j": busy_j - idle * (busy_end - busy_start),
               "recovery_s": recovery_end - busy_end, "recovery_j": recovery_j,
               "combined_incremental_j": busy_j + recovery_j - idle * (recovery_end - busy_start),
               "busy_start_epoch": busy_start, "busy_end_epoch": busy_end, "recovery_end_epoch": recovery_end,
               "idle_pre_start": pre_start, "idle_pre_end": pre_end,
               "idle_post_start": post_start, "idle_post_end": post_end}
    append_rows(args.output / "requests.csv", rows)
    append_rows(args.output / "blocks.csv", [summary])
    state = {"pre": before, "post": after}
    (args.output / f"block_{block}_residency.json").write_text(json.dumps(state, indent=2), encoding="utf-8")
    print(f"Block {block} {policy}: median {statistics.median(r['latency_s'] for r in rows):.3f} s, "
          f"busy gross {busy_j / len(rows):.2f} J/request", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="http://127.0.0.1:11437")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--lhm-url", default="http://127.0.0.1:8085")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    args.power, args.lhm_sensor, args.interval = "lhm,nvidia", "CPU Package", 0.2
    args.output.mkdir(parents=True, exist_ok=True)
    first_block = 0
    block_path = args.output / "blocks.csv"
    if block_path.exists():
        if not args.resume:
            parser.error("Output contains a run. Use --resume to continue it.")
        with block_path.open(encoding="utf-8", newline="") as f:
            finished = list(csv.DictReader(f))
        first_block = len(finished)
        if [row["policy"] for row in finished] != list(BLOCK_ORDER[:first_block]):
            parser.error("Completed blocks are out of order")
        with (args.output / "requests.csv").open(encoding="utf-8", newline="") as f:
            saved = list(csv.DictReader(f))
        if len(saved) != sum(int(row["n"]) for row in finished):
            parser.error("Saved requests and blocks disagree")
    if first_block == len(BLOCK_ORDER):
        return
    by_task = {task: [] for task in ev.TASKS}
    for row in ev.seeded(25, ev.TASKS):
        by_task[row[0]].append(row)
    rng = random.Random(5890)
    for items in by_task.values():
        rng.shuffle(items)
    samples = [row for task in ev.TASKS for row in by_task[task][:12]]
    warmups = [by_task[task][12] for task in ev.TASKS]
    rng.shuffle(samples)
    component_samples = []
    power = PowerLog([RecordedSource(source, component_samples) for source in make_sources(args)], args.interval)
    power.start()
    try:
        for block, policy in enumerate(BLOCK_ORDER[first_block:], first_block + 1):
            run_block(args, power, samples, warmups, block, policy)
    finally:
        power.close()
        append_rows(args.output / "power_samples.csv",
                    [{"epoch": t, "cumulative_j": j} for t, j in power.samples])
        append_rows(args.output / "component_power.csv", component_samples)


if __name__ == "__main__":
    main()
