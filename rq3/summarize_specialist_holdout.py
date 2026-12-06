"""Replay the frozen policy on paired real answers from the independent cohort."""
import csv
import json
import statistics
from collections import Counter

from specialist_holdout import DEST, identity
from rq3_specialist import write_csv
from rq3_sim import decide


def main():
    prompts = json.loads((DEST / "questions.json").read_text(encoding="utf-8"))
    config = json.loads((DEST / "policy.json").read_text(encoding="utf-8"))
    ids = {p["id"] for p in prompts}
    assert len(ids) == len(prompts) == len({identity(p["task"], p["prompt"]) for p in prompts}) == 200
    assert set(Counter(p["task"] for p in prompts).values()) == {50}
    answers = {}
    for tier in ("local", "cloud"):
        raw = list(map(json.loads, (DEST / f"{tier}.jsonl").read_text(encoding="utf-8").splitlines()))
        if len(raw) != 200 or {r["id"] for r in raw} != ids:
            raise ValueError(f"{tier}: expected 200 paired model outcomes, got {len(raw)}")
        answers[tier] = {r["id"]: r for r in raw}
    log = list(map(json.loads, (DEST / "gateway.jsonl").read_text(encoding="utf-8").splitlines()))
    events = {r["request_id"]: r for r in log if r["request_id"]}
    if events.keys() != ids:
        raise ValueError("Held-out gateway traces do not cover every prompt")
    rows = []
    policies = {"multi-local": "always-local", "always-cloud": "always-cloud",
                "multi-fit-rule": "fit-rule", "multi-cascade": "cascade",
                "multi-rule+cascade": "fit-rule+cascade"}
    for prompt in prompts:
        task, id_ = prompt["task"], prompt["id"]
        local, cloud = answers["local"][id_], answers["cloud"][id_]
        event = events[id_]
        if local["model"] != config["models"][task] or event["local_model"] != local["model"] or event["tier"] != "local":
            raise ValueError(f"Unexpected realized local routing for {id_}")
        for label, policy in policies.items():
            confidence = local["mean_logprob"] if local["status"] == 200 else None
            decision = decide(policy, task, local["score"], confidence if confidence is not None else float("-inf"),
                              config["thresholds"][task], config["local_tasks"])
            tier = "local" if decision in ("local", "keep") else "cloud"
            result = answers[tier][id_]
            rows.append({"id": id_, "task": task, "policy": label, "route": decision, "tier": tier,
                         "score": result["score"], "status": result["status"], "cloud_call": int(tier == "cloud")})
    write_csv(DEST / "policy_answers.csv", rows)
    lines = ["# Independent specialist holdout", "",
             "The 200 prompts contain 50 examples per task from the same four benchmark datasets. "
             "A seeded draw from dataset rows excluded normalized question/article matches to the archived RQ1 "
             "candidate responses and original load traces, and removed duplicate prompt identities within the study. "
             "Dataset names and source row indices are saved. Task assignments, the fitted rule, and confidence "
             "thresholds were locked using only the original 400 RQ1 questions before sampling.", "",
             "We collected actual Phi/Gemma responses through the Go gateway on the RTX 4060 and actual "
             "gpt-oss-120b responses from Groq on every prompt. Policies were then replayed over the paired responses "
             "with the frozen thresholds. The cloud column counts calls the deployed policy would make. "
             "The collection itself acquired a cloud answer for each prompt. Extract scores use token F1 "
             "rather than a model judge, and the overall metric is the mean of four equally represented tasks. "
             "Timing and carbon are outside the scope of this independent quality test.", "",
             "| Policy | Overall score | Yes/no | Classify | Extract F1 | Math | Cloud calls |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for label in policies:
        selected = [r for r in rows if r["policy"] == label]
        overall = statistics.mean(r["score"] for r in selected)
        subtotals = [statistics.mean(r["score"] for r in selected if r["task"] == t)
                     for t in ("yesno", "classify", "extract", "math")]
        calls = sum(r["cloud_call"] for r in selected)
        lines.append(f"| {label} | {overall:.4f} | " + " | ".join(f"{v:.3f}" for v in subtotals)
                     + f" | {calls}/200 ({calls/200:.1%}) |")
    lines.extend(["", f"Local HTTP failures: {sum(r['status'] != 200 for r in answers['local'].values())}. "
                  f"Local responses with token confidence: {sum(r['mean_logprob'] is not None for r in answers['local'].values())}/200.",
                  "", "[Frozen policy](policy.json) · [Question identities and sources](questions.json) · "
                  "[Policy-level scores](policy_answers.csv) · [Local gateway trace](gateway.jsonl)"])
    (DEST / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
