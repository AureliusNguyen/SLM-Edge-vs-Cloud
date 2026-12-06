"""Check GPU residency on an isolated Ollama server configured for two models."""
import argparse
import csv
import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "shuyuan_rq1"))
import rq1_eval as ev

MODELS = {"phi3.5:latest": ("yesno", "math"), "gemma2:2b": ("classify", "extract")}


def request(host, path, body=None):
    if body is not None:
        body = json.dumps(body).encode()
    req = urllib.request.Request(host + path, body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as response:
        return json.load(response)


def snapshot(host):
    cli = subprocess.check_output(["ollama", "ps"], text=True, encoding="utf-8",
                                  env={**os.environ, "OLLAMA_HOST": host}).strip()
    gpu = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=name,memory.total,memory.used", "--format=csv,noheader,nounits"],
        text=True,
    ).strip()
    return {"ollama_ps": cli, "nvidia_smi_name_total_used_mib": gpu,
            "models": request(host, "/api/ps")["models"]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="http://127.0.0.1:11436")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    items = {task: [] for task in ev.TASKS}
    for task, _, prompt, _ in ev.seeded(25, ev.TASKS):
        items[task].append(prompt)
    meta = {"server_version": request(args.host, "/api/version"),
            "baseline": snapshot(args.host), "num_ctx": 4096, "num_predict": 128,
            "keep_alive": "15m", "snapshots": []}
    fields = ("phase", "round", "model", "task", "load_ms", "total_ms", "prompt_tokens",
              "generated_tokens", "resident_models")
    with (args.output / "requests.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for index in range(9):
            phase = "warmup" if index == 0 else "alternate"
            for model, tasks in MODELS.items():
                task = tasks[index % len(tasks)]
                reply = request(args.host, "/api/chat", {
                    "model": model, "messages": ev.messages(task, items[task][index // 2]),
                    "stream": False, "keep_alive": "15m",
                    "options": {"num_ctx": 4096, "num_predict": 128, "temperature": 0},
                })
                state = snapshot(args.host)
                state.update(phase=phase, round=index, requested_model=model)
                meta["snapshots"].append(state)
                resident = [entry["name"] for entry in state["models"]]
                row = dict(phase=phase, round=index, model=model, task=task,
                           load_ms=round(reply["load_duration"] / 1e6, 3),
                           total_ms=round(reply["total_duration"] / 1e6, 3),
                           prompt_tokens=reply.get("prompt_eval_count"), generated_tokens=reply.get("eval_count"),
                           resident_models=";".join(resident))
                writer.writerow(row)
                f.flush()
                (args.output / "snapshots.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
                print(f"{phase} {index} {model} load={row['load_ms']:.3f} ms resident={resident}", flush=True)


if __name__ == "__main__":
    main()
