"""Run the original 2 req/s trace with real Ollama and Groq endpoints."""
import argparse
import json
import os
import subprocess
import time
from pathlib import Path

import run

ROOT = Path(__file__).resolve().parents[1]
MODES = {
    "static-cascade": (),
    "queue-only": ("-queue-spill",),
    "429-only": ("-quota-fallback",),
    "queue+429": ("-queue-spill", "-quota-fallback"),
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--ollama", default="http://127.0.0.1:11437")
    parser.add_argument("--address", default="127.0.0.1:18082")
    parser.add_argument("--cooldown", type=float, default=75)
    parser.add_argument("--modes", nargs="+", choices=MODES, default=("static-cascade", "queue-only"))
    args = parser.parse_args()
    if not os.environ.get("GROQ_API_KEY"):
        parser.error("GROQ_API_KEY is required")
    trace = json.loads((ROOT / "load/traces/poisson-uniform-r2-s1.json").read_text(encoding="utf-8"))
    config = ROOT / "rq3/results_specialist/holdout/policy.json"
    for index, mode in enumerate(args.modes):
        folder = args.output.resolve() / mode
        folder.mkdir(parents=True, exist_ok=False)
        command = [str(args.binary.resolve()), "-addr", args.address, "-ollama", args.ollama,
                   "-task-config", str(config), "-policy", "rule+cascade", "-log", str(folder / "gateway.jsonl"),
                   *MODES[mode]]
        if index:
            print(f"Waiting {args.cooldown:g} s between runs for provider limits to settle", flush=True)
            time.sleep(args.cooldown)
        with (folder / "server.log").open("w", encoding="utf-8") as log:
            proc = subprocess.Popen(command, cwd=ROOT, stderr=log)
            try:
                time.sleep(2)
                if proc.poll() is not None:
                    raise RuntimeError(f"Gateway startup failed: {folder / 'server.log'}")
                url = "http://" + args.address
                for task, prompt in (("yesno", "Is the sky blue?"), ("classify", "Article: A team won the game.")):
                    status, *_ = run.send(url, task, prompt, "local", 45)
                    if status != 200:
                        raise RuntimeError(f"Warm-up failed for {task}: {status}")
                print(f"Starting {mode}: {len(trace['requests'])} live requests", flush=True)
                rows = run.run(trace, url, timeout=60)
                run.write_csv(rows, folder / "requests.csv")
                print(run.summary(rows, mode), flush=True)
            finally:
                proc.terminate()
                proc.wait(timeout=10)


if __name__ == "__main__":
    main()
