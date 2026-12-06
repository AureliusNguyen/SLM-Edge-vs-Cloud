"""Drive the live Go gateway over the archived trace against controlled local upstreams."""
import argparse
import csv
import hashlib
import json
import socket
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import run

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "rq3"))
from rq3_specialist import aligned_answers
import rq3_sim as sim

OUTPUT = ROOT / "load" / "results" / "adaptive"
POLICY = ROOT / "rq3" / "results_specialist" / "holdout" / "policy.json"
MODES = {
    "task-rule": ("task-rule", ()),
    "rule+cascade": ("rule+cascade", ()),
    "queue-only": ("rule+cascade", ("-queue-spill",)),
    "429-only": ("rule+cascade", ("-quota-fallback",)),
    "queue+429": ("rule+cascade", ("-queue-spill", "-quota-fallback")),
}
TAGS = {"phi3.5:latest": "phi35", "gemma2:2b": "gemma2"}


class Fixture(ThreadingHTTPServer):
    request_queue_size = 512
    daemon_threads = True


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        return

    def reply(self, status, data):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.reply(200, {})

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def do_POST(self):
        experiment, tier = self.path.strip("/").split("/")[:2]
        state = self.server.scenarios[experiment]
        idx = int(self.headers["X-Request-ID"])
        row = state["trace"]["requests"][idx]
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        task = row["task"]
        model = TAGS[body["model"]] if tier == "local" else "cloud"
        paired_index = int.from_bytes(hashlib.sha256(f"{task}:{idx}".encode()).digest()[:4]) % 100
        correct, lp = self.server.answers[model][task][paired_index]
        if tier == "local":
            latency = self.server.cost[model][task]["latency_s"]
            if idx == state["straggler"]:
                latency = 12
            with state["local_lock"]:
                time.sleep(latency * self.server.scale)
        else:
            if 55 <= idx < 84 or 135 <= idx < 155:
                time.sleep(.06 * self.server.scale)
                self.reply(429, {"error": "controlled quota rejection"})
                return
            time.sleep(self.server.cost["cloud"][task]["latency_s"] * self.server.scale)
        gold = row["gold"]
        answer = (gold[0] if isinstance(gold, list) else gold) if correct else ""
        self.reply(200, {"choices": [{"message": {"content": answer},
                                     "logprobs": {"content": [{"logprob": lp}]}}]})


def endpoint():
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    with listener:
        return f"127.0.0.1:{listener.getsockname()[1]}"


def wait_ready(process, url):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline and process.poll() is None:
        try:
            urllib.request.urlopen(url + "/ready", timeout=.5).close()
        except urllib.error.HTTPError:
            time.sleep(.12)
            return
        except OSError:
            time.sleep(.1)
    raise RuntimeError("Gateway could not start")


def run_one(binary, server, name, mode, trace, directory):
    directory.mkdir(parents=True, exist_ok=True)
    address = endpoint()
    backend = f"http://127.0.0.1:{server.server_port}/{name}"
    base, options = MODES[mode]
    log = directory / "gateway.jsonl"
    if log.exists():
        raise FileExistsError(f"{log} already exists")
    arguments = [str(binary), "-addr", address, "-policy", base, "-task-config", str(POLICY),
                 "-ollama", backend + "/local", "-cloud-url", backend + "/cloud", "-log", str(log),
                 "-local-time-scale", str(server.scale), *options]
    with (directory / "server.log").open("w", encoding="utf-8") as output:
        process = subprocess.Popen(arguments, cwd=ROOT, stderr=output)
        try:
            wait_ready(process, "http://" + address)
            scaled = {**trace, "requests": [{**r, "deadline": r["deadline"] * server.scale,
                                              "at": r["at"] * server.scale} for r in trace["requests"]]}
            rows = run.run(scaled, "http://" + address, timeout=45)
        finally:
            process.terminate()
            process.wait(timeout=10)
    events = {int(row["request_id"]): row for row in map(json.loads, log.read_text(encoding="utf-8").splitlines())}
    if len(events) != len(rows):
        raise RuntimeError(f"{name}: missing gateway log records ({len(events)} of {len(rows)})")
    local_wh = lambda e: max(0, server.cost[TAGS[e["local_model"]]][e["task"]]["device_wh"])
    for row in rows:
        event = events[row["id"]]
        calls = event["tiers_called"] or []
        row["reason"] = event["reason"]
        row["on_time_correct"] = int(not row["missed"] and (row["score"] or 0) >= .5)
        row["cloud_attempts"] = calls.count("cloud")
        accepted_cloud = row["cloud_attempts"] and not (55 <= row["id"] < 84 or 135 <= row["id"] < 155)
        row["gco2_est"] = calls.count("local") * local_wh(event) * .42 + int(accepted_cloud) * .084
    run.write_csv(rows, directory / "requests.csv")
    good = sum(r["on_time_correct"] for r in rows)
    results = {"rate": trace["rate"], "mode": mode, "n": len(rows), "on_time_correct": good,
               "goodput_fraction": good / len(rows), "miss_fraction": statistics.mean(r["missed"] for r in rows),
               "cloud_attempts": sum(r["cloud_attempts"] for r in rows),
               "spillovers": sum("queue spillover" in r["reason"] for r in rows),
               "local_quota_fallbacks": sum("quota fallback" in r["reason"] for r in rows),
               "gco2_per_ontime_correct": sum(r["gco2_est"] for r in rows) / good if good else None,
               "max_dispatch_lag_sim_s": max(r["dispatched"] - r["at"] for r in rows) / server.scale}
    print(f"{mode} {trace['rate']:g} req/s: {good}/{len(rows)} on time and correct", flush=True)
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("--scale", type=float, default=.12)
    parser.add_argument("--jobs", type=int, default=12)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    traces = [json.loads(path.read_text(encoding="utf-8"))
              for path in sorted((ROOT / "load" / "traces").glob("poisson-uniform-*-s1.json"))]
    if len(traces) != 4 or not 0 < args.scale <= 1:
        parser.error("Expected the four archived uniform Poisson traces and scale in (0, 1]")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with Fixture(("127.0.0.1", 0), Handler) as server:
        server.answers = aligned_answers()
        server.cost = {m: sim.load_local_cost(m, "gpu") for m in TAGS.values()}
        server.cost["cloud"] = sim.load_cloud_cost("wifi")
        server.scale = args.scale
        server.scenarios = {}
        jobs = []
        for trace in traces:
            for mode in MODES:
                name = f"{trace['rate']:g}-{mode}"
                straggler = next(r["id"] for r in trace["requests"] if r["id"] >= 30 and r["task"] == "extract")
                server.scenarios[name] = {"trace": trace, "local_lock": threading.Lock(), "straggler": straggler}
                jobs.append((args.binary.resolve(), server, name, mode, trace, output / name))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with ThreadPoolExecutor(max_workers=args.jobs) as workers:
                futures = [workers.submit(run_one, *job) for job in jobs]
                results = [item.result() for item in futures]
        finally:
            server.shutdown()
    results.sort(key=lambda r: (r["rate"], tuple(MODES).index(r["mode"])))
    with (output / "summary.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(results[0]))
        writer.writeheader()
        writer.writerows(results)
    (output / "settings.json").write_text(json.dumps({"time_scale": args.scale, "jobs": args.jobs}) + "\n")


if __name__ == "__main__":
    main()
