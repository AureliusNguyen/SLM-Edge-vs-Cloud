"""Re-ask the questions of a live delay run that are missing or were still rate-limited (HTTP 429)
after rq1_eval.py's retries, slowly, through the same gateway, and rewrite the CSV in question order.

    python rq3/delay_fill.py rq3/results/delay/live_rule_cascade_300ms.csv --gateway http://localhost:8081
"""
import argparse
import csv
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "shuyuan_rq1"))
import rq1_eval as ev  # noqa: E402


def answered(row):
    reason = row["reason"]
    return row["tier"] in ("local", "cloud") and not (
        reason[:3].isdigit() or reason.startswith("request failed:")
    )


def save(path, fields, rows):
    directory = os.path.dirname(os.path.abspath(path))
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=directory, newline="", encoding="utf-8",
                                         delete=False) as f:
            temporary = f.name
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        os.replace(temporary, path)
    finally:
        if temporary is not None and os.path.exists(temporary):
            os.unlink(temporary)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("csv")
    p.add_argument("--gateway", default="http://localhost:8081")
    p.add_argument("-n", type=int, default=25)
    p.add_argument("--gap", type=float, default=12, help="seconds between requests (Groq: 8k tokens/min)")
    a = p.parse_args()
    with open(a.csv, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    label = rows[0]["run"]
    fields = list(rows[0])
    have = {(r["task"], r["question"]): r for r in rows}
    items = ev.seeded(a.n, list(ev.TASKS))
    order = [(task, question) for task, question, _, _ in items]
    if len(have) != len(rows) or not have.keys() <= set(order):
        p.error("CSV has duplicate questions or does not match the sampled dataset")
    for task, question, prompt, gold in items:
        key = (task, question)
        if key in have and answered(have[key]):
            continue
        tier, reason, reply, seconds, logprob = ev.ask(a.gateway, task, prompt, None, retries=2)
        s, verdict = ev.verdict(task, reply, gold)
        row = {"run": label, "task": task, "tier": tier, "forced": "", "score": s, "verdict": verdict,
               "seconds": round(seconds, 2), "mean_logprob": None if logprob is None else round(logprob, 4),
               "gold": ev.show_gold(gold), "reply": reply.strip(), "question": question, "reason": reason}
        if not answered(row):
            print(f"{task}: stopping on upstream failure: {reason[:120]}", flush=True)
            break
        have[key] = row
        save(a.csv, fields, (have[item] for item in order if item in have))
        print(f"{task:8} -> {tier:5} {verdict[:12]:12} {seconds:5.1f}s", flush=True)
        time.sleep(a.gap)
    completed = sum(map(answered, have.values()))
    print(f"{completed}/{len(items)} questions answered")
    return int(completed != len(items))


if __name__ == "__main__":
    sys.exit(main())
