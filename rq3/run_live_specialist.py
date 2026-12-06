"""Measure three policies end-to-end through the serial Go gateway power logger."""
import argparse
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from check_dual_residency import ev, request, snapshot
from rq3_specialist import OUTPUT, write_csv
from specialist_holdout import questions

ROOT = Path(__file__).resolve().parents[1]
PHI = "phi3.5:latest"
GEMMA = "gemma2:2b"
MODES = ("phi-local", "multi-local", "multi-cascade")


def wait_gateway(url, process):
    deadline = time.monotonic() + 75
    while time.monotonic() < deadline and process.poll() is None:
        try:
            urllib.request.urlopen(url + "/ready", timeout=.5).close()
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return
            raise
        except OSError:
            time.sleep(.5)
    raise RuntimeError("Power-instrumented gateway did not become ready")


def warm(host, models):
    for model in request(host, "/api/ps")["models"]:
        request(host, "/api/chat", {"model": model["name"], "messages": [], "keep_alive": 0})
    deadline = time.monotonic() + 15
    while request(host, "/api/ps")["models"]:
        if time.monotonic() >= deadline:
            raise RuntimeError("Previous models did not unload")
        time.sleep(.25)
    for model in models:
        request(host, "/api/chat", {"model": model, "messages": [{"role": "user", "content": "Reply: ready."}],
                                    "stream": False, "keep_alive": "30m",
                                    "options": {"num_ctx": 4096, "num_predict": 16}})
    time.sleep(15)


def checked_snapshot(host, models):
    state = snapshot(host)
    if {m["name"] for m in state["models"]} != set(models) or state["ollama_ps"].count("100% GPU") != len(models):
        raise RuntimeError(f"Unexpected Ollama residency: {state['ollama_ps']}")
    return state


def query(url, row, force):
    headers = {"Content-Type": "application/json", "X-Task-Type": row["task"], "X-Request-ID": row["id"]}
    if force:
        headers["X-Force-Tier"] = "local"
    payload = {"messages": ev.messages(row["task"], row["prompt"]), "temperature": 0,
               "max_tokens": 512, "logprobs": True}
    req = urllib.request.Request(url + "/v1/chat/completions", json.dumps(payload).encode(), headers)
    start = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=90) as response:
            result = json.load(response)
            answer = result["choices"][0]["message"]["content"] or ""
            status, error, route = response.status, "", response.headers.get("X-Route", "")
    except urllib.error.HTTPError as e:
        status, error, route, answer = e.code, e.read().decode(errors="replace"), e.headers.get("X-Route", ""), ""
    elapsed = time.monotonic() - start
    score, _ = ev.verdict(row["task"], answer, row["gold"])
    return {"id": row["id"], "task": row["task"], "latency_s": elapsed, "status": status,
            "route": route, "score": score or 0, "error": error, "answer": answer}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("--host", default="http://127.0.0.1:11437")
    parser.add_argument("--address", default="127.0.0.1:18082")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--modes", nargs="+", choices=MODES, default=MODES)
    args = parser.parse_args()
    if not os.environ.get("GROQ_API_KEY"):
        parser.error("GROQ_API_KEY is required")
    args.output.mkdir(parents=True, exist_ok=True)
    previous = json.loads((OUTPUT / "holdout/questions.json").read_text(encoding="utf-8"))
    selected = questions(args.output / "questions.json", per_task=25, seed=4060, excluded_prompts=previous)
    (args.output / "prompt_ids.json").write_text(json.dumps([r["id"] for r in selected], indent=2), encoding="utf-8")
    for mode in args.modes:
        folder = (args.output / mode).resolve()
        folder.mkdir(exist_ok=False)
        models = (PHI,) if mode == "phi-local" else (PHI, GEMMA)
        warm(args.host, models)
        before = checked_snapshot(args.host, models)
        command = [str(args.binary.resolve()), "-addr", args.address, "-ollama", args.host,
                   "-local-model", PHI, "-power", "lhm,nvidia", "-idle", "30s", "-log", str(folder / "gateway.jsonl")]
        if mode != "phi-local":
            command += ["-task-config", str(OUTPUT / "holdout/policy.json")]
        if mode == "multi-cascade":
            command += ["-policy", "cascade"]
        url = "http://" + args.address
        with (folder / "server.log").open("w", encoding="utf-8") as log:
            process = subprocess.Popen(command, cwd=ROOT, stderr=log)
            try:
                wait_gateway(url, process)
                print(f"{mode}: 100 serial instrumented requests", flush=True)
                for n, row in enumerate(selected, 1):
                    result = query(url, row, mode != "multi-cascade")
                    path = folder / "requests.jsonl"
                    with path.open("a", encoding="utf-8") as f:
                        f.write(json.dumps(result, ensure_ascii=False) + "\n")
                    if n % 25 == 0:
                        print(f"{mode}: {n}/100", flush=True)
                    time.sleep(.35)
                time.sleep(2)
                after = checked_snapshot(args.host, models)
                (folder / "residency.json").write_text(json.dumps({"pre": before, "post": after}, indent=2),
                                                       encoding="utf-8")
                rows = list(map(json.loads, (folder / "requests.jsonl").read_text(encoding="utf-8").splitlines()))
                write_csv(folder / "requests.csv", rows)
            finally:
                process.terminate()
                process.wait(timeout=10)


if __name__ == "__main__":
    main()
