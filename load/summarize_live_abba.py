"""Audit and summarize the two order-reversed real-provider load pairs."""
import csv
import hashlib
import json
import math
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "results/live_quota_abba"
TRACE = ROOT / "traces/poisson-uniform-r2-s1.json"
ORDER = (("static-cascade", "queue+429"), ("queue+429", "static-cascade"))


def summarize(pair, mode, trace):
    folder = OUT / f"pair-{pair}" / mode
    with (folder / "requests.csv").open(encoding="utf-8", newline="") as file:
        client = list(csv.DictReader(file))
    raw = (folder / "gateway.jsonl").read_text(encoding="utf-8").splitlines()
    logged = [r for r in map(json.loads, raw) if r["request_id"]]
    gateway = {int(r["request_id"]): r for r in logged}
    if len(client) != 200 or len(gateway) != len(logged) or len(gateway) != len(client):
        raise ValueError(f"Unexpected request coverage in {folder}")
    good = {}
    for row, scheduled in zip(client, trace):
        req_id = int(row["id"])
        if (req_id, row["task"], float(row["at"]), float(row["deadline"])) != (
            scheduled["id"], scheduled["task"], scheduled["at"], scheduled["deadline"]
        ):
            raise ValueError(f"Request order or timing changed at {folder}/{req_id}")
        if str(gateway[req_id]["status"]) != row["status"]:
            raise ValueError(f"Gateway and client status mismatch at {folder}/{req_id}")
        good[req_id] = bool(not int(row["missed"]) and float(row["score"] or 0) >= .5)
    cloud_calls = [r for r in logged if "cloud" in (r["tiers_called"] or [])]
    # A successful quota fallback recorded after a cloud call means the provider rejected it.
    provider_429 = sum(r["status"] == 429 or "quota fallback" in r["reason"] for r in cloud_calls)
    fallbacks = [r for r in logged if "quota fallback" in r["reason"] and r["status"] == 200]
    times = sorted(float(r["latency"]) for r in client)
    stats = {
        "pair": pair, "mode": mode, "first_arrival_utc": gateway[0]["time"],
        "last_arrival_utc": gateway[len(trace) - 1]["time"], "n": len(client), "on_time_correct": sum(good.values()),
        "deadline_miss": sum(int(r["missed"]) for r in client),
        "client_429": sum(r["status"] == "429" for r in client),
        "provider_429": provider_429, "cloud_attempts": len(cloud_calls),
        "cloud_rejection_fraction": provider_429 / len(cloud_calls) if cloud_calls else None,
        "successful_local_fallbacks": len(fallbacks),
        "on_time_correct_local_fallbacks": sum(good[int(r["request_id"])] for r in fallbacks),
        "queue_spillovers": sum("queue spillover" in r["reason"] for r in logged),
        "p50_s": statistics.median(times), "p95_s": times[math.ceil(.95 * len(times)) - 1],
        "max_dispatch_lag_s": max(float(r["dispatched"]) - float(r["at"]) for r in client),
    }
    return stats, good


def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    payload = TRACE.read_bytes()
    trace = json.loads(payload)["requests"]
    rows, paired = [], []
    for pair, modes in enumerate(ORDER, 1):
        outcomes = {}
        for mode in modes:
            stats, outcomes[mode] = summarize(pair, mode, trace)
            rows.append(stats)
        static, combined = (outcomes[m] for m in ("static-cascade", "queue+429"))
        gained = sum(combined[i] and not static[i] for i in static)
        lost = sum(static[i] and not combined[i] for i in static)
        paired.append({"pair": pair, "order": " then ".join(modes), "gained": gained,
                       "lost": lost, "net_on_time_correct": gained - lost,
                       "difference_pp": (gained - lost) / 2})
    write_csv(OUT / "runs.csv", rows)
    write_csv(OUT / "paired.csv", paired)
    text = ["# Same-session live load comparison", "",
            "Four runs repeat the original unscaled 2 requests/s Poisson trace (200 requests each) "
            "with warmed Phi/Gemma on one RTX 4060 and the same Groq account. The run order is "
            "static, combined queue + 429 fallback, combined, static. The runner waits 75 seconds "
            "between runs before warming and dispatching. Each run starts a fresh Go gateway with the same "
            "frozen task mapping, fitted task rule, and thresholds. The Ollama server remains running.",
            "", f"Trace SHA-256: `{hashlib.sha256(payload).hexdigest()}`.", "",
            "| Pair | Policy | On-time correct | Deadline misses | Provider 429 / cloud calls | Client 429 | On-time correct fallbacks | Queue spills | p95 (s) |",
            "|---:|---|---:|---:|---:|---:|---:|---:|---:|"]
    for r in rows:
        text.append(f"| {r['pair']} | {r['mode']} | {r['on_time_correct']}/200 | {r['deadline_miss']} | "
                    f"{r['provider_429']}/{r['cloud_attempts']} ({r['cloud_rejection_fraction']:.1%}) | "
                    f"{r['client_429']} | {r['on_time_correct_local_fallbacks']} | {r['queue_spillovers']} | {r['p95_s']:.3f} |")
    text.extend(["", "| Pair | Order | On-time correct only with combined | On-time correct only with static | Net difference |",
                 "|---:|---|---:|---:|---:|"])
    for r in paired:
        text.append(f"| {r['pair']} | {r['order']} | {r['gained']} | {r['lost']} | {r['difference_pp']:+.1f} pp |")
    text.extend(["", "Goodput counts successful replies that meet the per-task deadline and correctness rule "
                 "(token F1 ≥ 0.5 for extraction). Provider 429 counts actual cloud attempts that were rejected, "
                 "including quota errors recovered locally. Client 429 can also include cooldown responses "
                 "generated by the gateway. Rejection fractions therefore reflect the mix of cloud calls made "
                 "by each policy as well as provider conditions. Reversing the order helps balance drift, but "
                 "the runs are sequential and retest the same seed. With two run pairs, the measured differences "
                 "are descriptive. p95 includes fast errors as well as completed answers.",
                 "", "[Run metrics](runs.csv) · [Paired outcomes](paired.csv)"])
    (OUT / "README.md").write_text("\n".join(text) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
