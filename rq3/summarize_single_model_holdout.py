"""Audit the real single-model replies and compare them on the existing 200 prompts."""
import json
import statistics
from collections import Counter

import rq3_sim as sim
from rq3_specialist import OUTPUT, aligned_answers, select, write_csv
from specialist_holdout import TAGS
from specialist_uncertainty import holdout, read

DEST = OUTPUT / "holdout"
MODELS = {"phi-only": "phi35", "gemma-only": "gemma2"}


def jsonl(path):
    return list(map(json.loads, path.read_text(encoding="utf-8").splitlines()))


def audit(prompts):
    prompt_ids = [row["id"] for row in prompts]
    output = []
    for label, model in MODELS.items():
        answer_rows = jsonl(DEST / f"{model}-only.jsonl")
        logs = [r for r in jsonl(DEST / f"{model}-only-gateway.jsonl") if r["request_id"]]
        if [r["id"] for r in answer_rows] != prompt_ids or [r["request_id"] for r in logs] != prompt_ids:
            raise ValueError(f"{label}: incomplete, duplicate, or reordered records")
        expected = TAGS[model]
        for prompt, answer, log in zip(prompts, answer_rows, logs):
            if (log["local_model"], log["tier"], log["tiers_called"], log["status"]) != (
                expected, "local", ["local"], answer["status"]
            ) or answer["model"] != expected or answer["task"] != prompt["task"] or log["task"] != prompt["task"]:
                raise ValueError(f"{label}: unexpected route or mismatched status for {answer['id']}")
            output.append({"id": answer["id"], "task": answer["task"], "policy": label,
                           "route": "local", "tier": "local", "score": answer["score"],
                           "status": answer["status"], "cloud_call": 0})
        residency = (DEST / f"{model}-only-residency.txt").read_text(encoding="utf-8-sig")
        if len([line for line in residency.splitlines() if expected in line and "100% GPU" in line]) != 2:
            raise ValueError(f"{label}: incomplete GPU residency evidence")
    return output


def main():
    prompts = json.loads((DEST / "questions.json").read_text(encoding="utf-8"))
    ids = [r["id"] for r in prompts]
    if len(ids) != 200 or len(set(ids)) != 200 or set(Counter(r["task"] for r in prompts).values()) != {50}:
        raise ValueError("Expected 200 unique prompts and 50 per task")
    rows = audit(prompts)
    write_csv(DEST / "single_model_policy_answers.csv", rows)
    prior = read(DEST / "policy_answers.csv")
    for row in prior:
        row["status"], row["score"] = int(row["status"]), float(row["score"])
    train = {task: range(100) for task in sim.TASKS}
    _, _, selected = select(aligned_answers(), train)
    selected_label = next(label for label, name in MODELS.items() if name == selected)
    lines = ["# Independent 200 prompts with complete single-model baselines", "",
             "We reran the exact independent cohort with Phi-only and Gemma-only via the same "
             "Go gateway and RTX 4060. Each run used the original OpenAI-style request settings: temperature 0, "
             "4,096-token output cap, and requested log probabilities. GPU residency was verified before and after "
             "each run. No cloud calls were required for the new baselines. "
             "The specialist outcomes are the previously recorded per-prompt local responses. "
             "Inference was collected in separate sessions, so this comparison reports quality only.", "",
             f"The primary pure-local baseline is **{selected_label}**, chosen by mean task accuracy "
             "on the original 400 training prompts across the four candidate SLMs. The other single model "
             "is shown as a named comparator. Scores use exact correctness for yes/no, classification, and math, "
             "with token F1 for extraction and zero for failed requests.", "",
             "| Policy | Overall | Yes/no | Classify | Extract F1 | Math | HTTP failures |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    summary = []
    for label in (*MODELS, "multi-local"):
        group = [r for r in rows + prior if r["policy"] == label]
        means = {t: statistics.mean(r["score"] for r in group if r["task"] == t) for t in sim.TASKS}
        value = statistics.mean(r["score"] for r in group)
        failed = sum(r["status"] != 200 for r in group)
        summary.append({"policy": label, "overall": value, **means, "failures": failed})
        stats = " | ".join(f"{means[t]:.3f}" for t in sim.TASKS)
        lines.append(f"| {label} | {value:.2%} | {stats} | {failed} |")
    write_csv(DEST / "single_model_summary.csv", summary)
    lines.extend(["", "## Paired differences", "",
                  "| Specialist minus baseline | Difference (percentage points) | 95% CI |",
                  "|---|---:|---:|"])
    for r in holdout():
        if r["baseline"] in MODELS and r["metric"] == "score":
            lines.append(f"| Multi-local minus {r['baseline']} | {100*r['difference']:+.2f} | "
                         f"[{100*r['lower_95']:+.2f}, {100*r['upper_95']:+.2f}] |")
    config = json.loads((DEST / "policy.json").read_text(encoding="utf-8"))
    labels = {TAGS[model]: label for label, model in MODELS.items()}
    singles = {(r["policy"], r["id"]): r["score"] for r in rows}
    archived = {r["id"]: r["score"] for r in prior if r["policy"] == "multi-local"}
    recombined = {r["id"]: singles[labels[config["models"][r["task"]]], r["id"]] for r in prompts}
    agree = sum(abs(recombined[key] - archived[key]) < 1e-12 for key in recombined)
    lines.extend(["", "As a same-collection sensitivity check, applying the frozen task mapping to the "
                  f"two newly collected single-model answer sets yields {statistics.mean(recombined.values()):.2%}. "
                  f"The recombined and earlier live specialist scores agree on {agree}/200 individual prompts. "
                  "The recombined score comes from stored answers."])
    lines.extend(["", "The bootstrap resamples paired prompts within each of the four task strata. "
                  "There are 20,000 draws, with seed 5890. Intervals are pointwise.", "",
                  "[Per-prompt single-model scores](single_model_policy_answers.csv) · "
                  "[Summary CSV](single_model_summary.csv) · [Existing specialist results](README.md)"])
    (DEST / "SINGLE_MODEL_BASELINES.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
