"""Freeze the RQ1-trained specialist and gather independent paired model replies."""
import argparse
import csv
import hashlib
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from rq3_specialist import OUTPUT, aligned_answers, fit, select
import rq3_sim as sim
from check_dual_residency import ev

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "load"))
from trace import DATASETS, prompt_and_gold

DEST = OUTPUT / "holdout"
CLOUD = "openai/gpt-oss-120b"
TAGS = {"phi35": "phi3.5:latest", "gemma2": "gemma2:2b",
        "llama": "llama3.2:3b", "qwen_nothink": "qwen3:1.7b"}


def freeze():
    answers = aligned_answers()
    train = {t: range(100) for t in sim.TASKS}
    pair, mapping, _ = select(answers, train)
    thresholds = fit({t: answers[m][t] for t, m in mapping.items()}, answers["cloud"], train)
    config = {"models": {t: TAGS[m] for t, m in mapping.items()},
              "pair": list(pair), "thresholds": {t: thresholds[t] for t in sim.TASKS},
              "local_tasks": [t for t in sim.TASKS if t in thresholds["_rule"]],
              "training_questions_per_task": 100, "tolerance": .02, "sample_seed": 5890}
    path = DEST / "policy.json"
    if path.exists():
        if json.loads(path.read_text(encoding="utf-8")) != config:
            raise ValueError("The existing frozen policy differs from the RQ1 training results")
    else:
        path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return config


def normalize(value):
    return " ".join(re.findall(r"\w+", value.casefold()))


def identity(task, prompt):
    if task in ("yesno", "extract"):
        prompt = prompt.rsplit("\nQuestion:", 1)[-1]
    elif task == "classify":
        prompt = prompt.removeprefix("Article: ")
    return task, normalize(prompt)


def questions(path=None, per_task=50, seed=5890, excluded_prompts=()):
    path = path or DEST / "questions.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    used = set()
    for source in (ROOT / "shuyuan_rq1" / "results").glob("*.csv"):
        with source.open(encoding="utf-8", newline="") as f:
            used.update(identity(row["task"], row["question"]) for row in csv.DictReader(f))
    for source in (ROOT / "load" / "traces").glob("*.json"):
        used.update(identity(row["task"], row["prompt"])
                    for row in json.loads(source.read_text(encoding="utf-8"))["requests"])
    used.update(identity(row["task"], row["prompt"]) for row in excluded_prompts)
    rng = random.Random(seed)
    output = []
    for task, dataset in DATASETS.items():
        total = ev.fetch(*dataset, 0, 1)["num_rows_total"]
        offsets = list(range(20, total - 19, 20))
        rng.shuffle(offsets)
        accepted = []
        for offset in offsets:
            for position, item in enumerate(ev.fetch(*dataset, offset, 20)["rows"], offset):
                prompt, gold = prompt_and_gold(task, item["row"])
                key = identity(task, prompt)
                if key in used:
                    continue
                used.add(key)
                accepted.append(dict(task=task, dataset=dataset[0], row_index=item.get("row_idx", position),
                                     prompt=prompt, gold=gold))
            if len(accepted) >= per_task + 10:
                break
        if len(accepted) < per_task:
            raise ValueError(f"Need {per_task} independent prompts for {task}")
        rng.shuffle(accepted)
        for row in accepted[:per_task]:
            row["id"] = hashlib.sha256((task + "\n" + row["prompt"]).encode()).hexdigest()[:16]
            output.append(row)
        print(f"{task}: selected {per_task} deduplicated prompts", flush=True)
    rng.shuffle(output)
    path.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return output


def call_cloud(prompt, task):
    headers = {"Authorization": "Bearer " + os.environ["GROQ_API_KEY"],
               "User-Agent": "slm-gateway/0.1", "Content-Type": "application/json"}
    body = {"model": CLOUD, "messages": ev.messages(task, prompt), "temperature": 0, "max_tokens": 4096}
    req = urllib.request.Request("https://api.groq.com/openai/v1/chat/completions",
                                 json.dumps(body).encode(), headers)
    for attempt in range(7):
        try:
            with urllib.request.urlopen(req, timeout=120) as response:
                return json.load(response)
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")
            if e.code == 429 and ("tokens per day" in detail.casefold() or "daily" in detail.casefold()):
                raise RuntimeError("Groq daily quota exhausted; saved answers can be resumed") from e
            if attempt == 6 or e.code != 429 and e.code < 500:
                raise
            retry = e.headers.get("Retry-After", "")
            wait = float(retry) if re.fullmatch(r"\d+(\.\d+)?", retry) else min(60, 8 * 2**attempt)
            print(f"Groq HTTP {e.code}; waiting {min(90, wait):.1f}s", flush=True)
            time.sleep(min(90, wait))


def collect(tier, host, config, prompts, fixed_model=None):
    name = f"{fixed_model}-only" if fixed_model else tier
    path = DEST / f"{name}.jsonl"
    done = {row["id"] for row in map(json.loads, path.read_text(encoding="utf-8").splitlines())} if path.exists() else set()
    with path.open("a", encoding="utf-8") as output:
        for item in prompts:
            if item["id"] in done:
                continue
            task = item["task"]
            model = (TAGS[fixed_model] if fixed_model else config["models"][task]) if tier == "local" else CLOUD
            start = time.monotonic()
            try:
                if tier == "local":
                    body = {"model": "auto", "messages": ev.messages(task, item["prompt"]),
                            "temperature": 0, "max_tokens": 4096, "logprobs": True}
                    req = urllib.request.Request(host + "/v1/chat/completions", json.dumps(body).encode(), {
                        "X-Task-Type": task, "X-Force-Tier": "local",
                        "X-Request-ID": item["id"], "Content-Type": "application/json",
                    })
                    with urllib.request.urlopen(req, timeout=180) as response:
                        result = json.load(response)
                        if response.headers.get("X-Route") != "local":
                            raise RuntimeError("Forced-local holdout request did not use the local tier")
                else:
                    result = call_cloud(item["prompt"], task)
                choice = result["choices"][0]
                reply = choice["message"]["content"] or ""
                lp = ev.mean_logprob(choice)
                status, error = 200, ""
            except urllib.error.HTTPError as exc:
                if tier != "local" or exc.code != 500:
                    raise
                reply, lp, status = "", None, exc.code
                error = exc.read().decode(errors="replace")
            score, _ = ev.verdict(task, reply, item["gold"])
            output.write(json.dumps({"id": item["id"], "model": model, "task": task,
                                     "status": status, "error": error, "score": score or 0,
                                     "mean_logprob": lp, "elapsed_s": time.monotonic() - start,
                                     "reply": reply}, ensure_ascii=False) + "\n")
            output.flush()
            done.add(item["id"])
            if len(done) % 10 == 0:
                print(f"{name} {len(done)}/{len(prompts)}", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("prepare", "local", "cloud"))
    parser.add_argument("--host", default="http://127.0.0.1:11437")
    parser.add_argument("--fixed-local-model", choices=("phi35", "gemma2"))
    args = parser.parse_args()
    if args.fixed_local_model and args.mode != "local":
        parser.error("--fixed-local-model requires local mode")
    DEST.mkdir(parents=True, exist_ok=True)
    config = freeze()
    prompts = questions()
    if args.mode != "prepare":
        collect(args.mode, args.host, config, prompts, args.fixed_local_model)


if __name__ == "__main__":
    main()
