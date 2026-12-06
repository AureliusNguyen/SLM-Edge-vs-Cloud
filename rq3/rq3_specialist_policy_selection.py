"""Select the single model or model pair for each policy using training replay only."""
import itertools
import statistics
from types import SimpleNamespace

import rq3_sim as sim
from rq3_specialist import CANDIDATES, MULTI, OUTPUT, SINGLE, aggregate, aligned_answers, fit, write_csv


def evaluate():
    answers = aligned_answers()
    cloud = answers["cloud"]
    local_cost = {model: sim.load_local_cost(model, "gpu") for model in CANDIDATES}
    cloud_cost = sim.load_cloud_cost("wifi")
    prices = sim.Prices(SimpleNamespace(ci_edge=420, ci_dc=350, cloud_wh=.24,
                                        cloud_wh_per_1k_tokens=83.1, price_in=.15, price_out=.6))
    rows = []
    model_sets = [("single", model, (model,)) for model in CANDIDATES]
    model_sets += [("pair", "+".join(pair), pair) for pair in itertools.combinations(CANDIDATES, 2)]
    for repeat in range(50):
        splits = {task: sim.folds(len(cloud[task]), seed=1000 * repeat + k)
                  for k, task in enumerate(sim.TASKS)}
        for side in (0, 1):
            train = {task: splits[task][side] for task in sim.TASKS}
            test = {task: splits[task][1 - side] for task in sim.TASKS}
            configurations = {}
            for kind, name, models in model_sets:
                mapping = {task: max(models, key=lambda m: sum(answers[m][task][i][0] for i in train[task]))
                           for task in sim.TASKS}
                local = {task: answers[model][task] for task, model in mapping.items()}
                cost = {task: local_cost[model][task] for task, model in mapping.items()}
                configurations[kind, name] = (mapping, local, cost, fit(local, cloud, train))
            for kind, policies in (("single", SINGLE), ("pair", MULTI.values())):
                candidates = {name: config for (group, name), config in configurations.items() if group == kind}
                for policy in policies:
                    def score(config, indices, upper=False):
                        _, local, cost, thresholds = config
                        total, _ = sim.run_policy(policy, local, cloud, cost, cloud_cost, prices,
                                                  upper, thresholds, indices)
                        return sim.summarize(total)

                    train_scores = {name: score(config, train) for name, config in candidates.items()}
                    winner = max(train_scores, key=lambda name: (
                        train_scores[name]["accuracy"], -train_scores[name]["gco2"],
                        -train_scores[name]["latency_s"],
                    ))
                    config = candidates[winner]
                    for scenario, upper in (("low", False), ("upper", True)):
                        rows.append({"repeat": repeat, "side": side,
                                     "model": f"policy-selected-{kind}", "policy": policy,
                                     "cloud_energy": scenario, "winner": winner, **config[0],
                                     "train_accuracy": train_scores[winner]["accuracy"],
                                     **score(config, test, upper)})
    return rows


def main():
    rows = evaluate()
    write_csv(OUTPUT / "policy_selection_folds.csv", rows)
    write_csv(OUTPUT / "policy_selection_averages.csv", aggregate(rows))


if __name__ == "__main__":
    main()
