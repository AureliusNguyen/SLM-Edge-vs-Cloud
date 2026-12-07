# Recompute RQ3 carbon under three ways of estimating cloud energy. Edge energy stays measured
# (RQ2), grids stay eGRID (edge 420, data center 350 gCO2e/kWh), accuracy does not change.
#
#   pip install ecologits
#   python3 rq3/carbon_methods.py      # writes rq3/results/carbon_methods.md and .png
import functools
import warnings
from pathlib import Path
from types import SimpleNamespace

import matplotlib
from ecologits.tracers.utils import llm_impacts

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter, LogLocator, NullFormatter

import rq3_sim as sim
import rq3_specialist as specialist

EDGE_GRID = 420
CLOUD_GRID = 350
PER_CALL_WH = 0.24
PER_1K_TOKENS_WH = 83.1
SINGLE_MODEL = "llama"
PER_TASK_MODELS = ("llama", "phi35", "gemma2")
SINGLE_POLICIES = ("always-local", "always-cloud", "task-rule", "cascade", "rule+cascade", "oracle")
SPECIALIST_POLICIES = ("multi-local", "multi-fit-rule", "multi-cascade", "multi-rule+cascade")
OUT = Path(__file__).resolve().parent / "results" / "carbon_methods.md"
FIGURE = OUT.with_suffix(".png")
PLOTTED = {
    "always-local": ("local only", "Llama"), "task-rule": ("task-rule", "Llama"),
    "cascade": ("cascade", "Llama"), "rule+cascade": ("rule+cascade", "Llama"),
    "multi-local": ("local only", "Phi + Gemma"), "multi-cascade": ("cascade", "Phi + Gemma"),
    "always-cloud": ("always-cloud", "Cloud only"),
}
STYLE = {"Llama": ("#2a78d6", "o"), "Phi + Gemma": ("#eb6834", "s"), "Cloud only": ("#555555", "D")}
PANEL_TITLES = {"per call (0.24 Wh)": "0.24 Wh per request", "EcoLogits": "EcoLogits",
                "per token (83.1 Wh/1k)": "83.1 Wh per 1,000 tokens"}


@functools.lru_cache(maxsize=None)
def ecologits_wh(output_tokens, latency_s):
    """gpt-oss-120b on EcoLogits' reference H100 server, data-center PUE included."""
    with warnings.catch_warnings():
        # The newer text_impacts() cannot resolve models hosted outside the big providers yet.
        warnings.simplefilter("ignore", DeprecationWarning)
        impacts = llm_impacts(provider="huggingface_hub", model_name="openai/gpt-oss-120b",
                              output_token_count=output_tokens, request_latency=latency_s,
                              electricity_mix_zone="USA")
    return impacts.energy.value.mean * 1000


METHODS = {
    "per call (0.24 Wh)": lambda cost: PER_CALL_WH,
    "EcoLogits": lambda cost: ecologits_wh(round(cost["output_tokens"]), round(cost["latency_s"], 3)),
    "per token (83.1 Wh/1k)": lambda cost: cost["output_tokens"] / 1000 * PER_1K_TOKENS_WH,
}


class MethodPrices(sim.Prices):
    """RQ3's cost model with the cloud energy of a call set by one method."""

    def __init__(self, cloud_wh):
        super().__init__(SimpleNamespace(ci_edge=EDGE_GRID, ci_dc=CLOUD_GRID, cloud_wh=0.0,
                                         cloud_wh_per_1k_tokens=0.0, price_in=.15, price_out=.6))
        self.cloud_wh = cloud_wh

    def cloud(self, cost, upper):
        result = super().cloud(cost, upper=False)
        wh = self.cloud_wh(cost)
        result["cloud_wh"] = wh
        result["gco2"] += wh * CLOUD_GRID / 1000
        return result


def single_model(prices):
    averages, *_ = sim.evaluate(SINGLE_MODEL, "gpu", "wifi", False, prices, 0.02, 50)
    return {policy: averages[policy] for policy in SINGLE_POLICIES}


def specialists(prices):
    scores, _ = specialist.evaluate(prices)
    rows = specialist.aggregate(scores)
    return {r["policy"]: r for r in rows
            if r["model"] == "specialist" and r["cloud_energy"] == "low" and r["policy"] in SPECIALIST_POLICIES}


def results():
    by_method = {}
    for name, cloud_wh in METHODS.items():
        prices = MethodPrices(cloud_wh)
        by_method[name] = {**single_model(prices), **specialists(prices)}
        print(f"done: {name}")
    return by_method


def cloud_cleaner_tasks():
    """Per model and device profile, the tasks where one cloud call emits less than one local answer."""
    cloud = sim.load_cloud_cost("wifi")
    found = []
    for model in PER_TASK_MODELS:
        for profile in sim.profiles_for(model):
            local = sim.load_local_cost(model, profile)
            for task in sim.TASKS:
                local_g = max(local[task]["device_wh"], 0.0) * EDGE_GRID / 1000
                for method, cloud_wh in METHODS.items():
                    cloud_g = (max(cloud[task]["device_wh"], 0.0) * EDGE_GRID + cloud_wh(cloud[task]) * CLOUD_GRID) / 1000
                    if cloud_g < local_g:
                        found.append((model, profile, task, method, local_g, cloud_g))
    return found


def markdown(by_method):
    methods = list(by_method)
    first = by_method[methods[0]]
    cloud_cost = sim.load_cloud_cost("wifi")
    lines = [
        "# Carbon under three cloud-energy methods", "",
        "Same replay as RQ3 (Llama 3.2 3B and the two-model specialists, GPU laptop, Wi-Fi, 50 x 2-fold "
        "cross-validation). Only the cloud energy per call changes. gCO2e per request, operational only.", "",
        "| policy | accuracy | cloud calls/req | " + " | ".join(methods) + " |",
        "|---|---|---|" + "---|" * len(methods),
    ]
    for policy in (*SINGLE_POLICIES, *SPECIALIST_POLICIES):
        grams = " | ".join(f"{by_method[m][policy]['gco2']:.4f}" for m in methods)
        lines.append(f"| {policy} | {first[policy]['accuracy']:.3f} | "
                     f"{first[policy]['cloud_calls_per_req']:.2f} | {grams} |")
    lines += ["", "Cloud energy per call by task (Wh):", "",
              "| task | output tokens | " + " | ".join(methods) + " |", "|---|---|" + "---|" * len(methods)]
    for task, cost in cloud_cost.items():
        lines.append(f"| {task} | {cost['output_tokens']:.0f} | "
                     + " | ".join(f"{METHODS[m](cost):.3f}" for m in methods) + " |")
    lines += ["", "Ratio always-cloud / always-local carbon: "
              + ", ".join(f"{m} {by_method[m]['always-cloud']['gco2'] / by_method[m]['always-local']['gco2']:.1f}x"
                          for m in methods) + "."]
    lines += ["", "Tasks where one cloud call emits less than one local answer (all others: local is cleaner):", "",
              "| model | profile | task | method | local g | cloud g |", "|---|---|---|---|---|---|"]
    lines += [f"| {m} | {p} | {t} | {method} | {lg:.4f} | {cg:.4f} |" for m, p, t, method, lg, cg in cloud_cleaner_tasks()]
    return "\n".join(lines) + "\n"


def plot(by_method):
    fig, axes = plt.subplots(1, len(by_method), figsize=(7.2, 2.6), sharey=True)
    for ax, (method, policies) in zip(axes, by_method.items()):
        for policy, (label, group) in PLOTTED.items():
            color, marker = STYLE[group]
            x, y = policies[policy]["gco2"], policies[policy]["accuracy"]
            ax.scatter(x, y, s=28, color=color, marker=marker, edgecolors="white", linewidths=0.8, zorder=3,
                       label=group)
            left = policy == "multi-cascade"
            ax.annotate(label, (x, y), xytext=(-4 if left else 4, 3 if left else -3 if group == "Phi + Gemma" else 3),
                        textcoords="offset points", ha="right" if left else "left", fontsize=6.5, color="#333333")
        ax.set_xscale("log")
        grams = [p["gco2"] for p in policies.values()]
        ax.xaxis.set_major_locator(LogLocator(subs=(1,) if max(grams) / min(grams) > 100 else (1, 2, 5)))
        ax.xaxis.set_major_formatter(FuncFormatter(lambda value, _: f"{value:g}"))
        ax.xaxis.set_minor_formatter(NullFormatter())
        ax.set_title(PANEL_TITLES[method], fontsize=8.5)
        ax.set_xlabel("gCO$_2$e per request (log scale)", fontsize=7.5)
        ax.tick_params(labelsize=7)
        ax.grid(alpha=0.25, linewidth=0.6)
        ax.spines[["top", "right"]].set_visible(False)
    axes[0].set_ylabel("accuracy", fontsize=7.5)
    handles, labels = axes[0].get_legend_handles_labels()
    unique = dict(zip(labels, handles))
    fig.legend(unique.values(), unique.keys(), loc="upper center", ncol=3, fontsize=7, frameon=False)
    fig.tight_layout(rect=(0, 0, 1, 0.9))
    fig.savefig(FIGURE, dpi=200)


def main():
    by_method = results()
    OUT.write_text(markdown(by_method), encoding="utf-8")
    plot(by_method)
    print(f"wrote {OUT} and {FIGURE}")


if __name__ == "__main__":
    main()
