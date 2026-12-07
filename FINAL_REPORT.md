# Small Language Models at the Edge or in the Cloud? Quality, Latency, and Carbon-Aware Routing

**CSCI 8980 Course Project** · Leo Nguyen, Shuyuan (Duwen), and Faishal

---

## Abstract

Running small language models (SLMs) directly on edge devices avoids network round-trips, API fees, and data-center emissions, yet small models lag behind frontier cloud models on reasoning-intensive tasks and can stall behind serial local queues under bursty traffic. We design, instrument, and evaluate an edge–cloud routing gateway that arbitrates request by request between local quantized SLMs served via Ollama on an RTX 4060 laptop and `openai/gpt-oss-120b` served in the cloud by Groq. Across a 400-question benchmark spanning four task types, a static task rule retains 50% of traffic locally and cuts estimated operational carbon roughly in half under a conservative cloud-energy baseline, trading 3.8–5.7 percentage points of accuracy across Llama 3.2 3B, Phi-3.5 mini, and Gemma 2 2B. Combining two complementary local specialists—Phi-3.5 mini for math and yes/no questions and Gemma 2 2B for classification and extraction—raises pure-local held-out accuracy from 76.68% to **84.05%** with zero cloud calls while keeping both models simultaneously resident inside 8 GB of GPU memory. Adding a task-specific confidence cascade (`Multi-cascade`) reaches 87.96% held-out accuracy using the cloud on just 24.88% of requests, and scores 85.16% on 200 independent prompts versus 87.13% for `always-cloud` (difference −1.96 points, paired 95% CI [−5.79, 1.81]) while keeping 74% of requests local. A dedicated lifecycle and grid-sensitivity analysis shows that carbon-only routing collapses to `always-local`, that 2024 hourly MISO grid fluctuations shift annual emissions by at most 1% for hybrid policies, and that an upper-bound token-proportional cloud energy model reverses policy carbon rankings in favor of cascades that keep long math generations on the device. In a separate 100-prompt end-to-end gateway run, the cascade scored 83.26% with 25 cloud calls, versus 78.26% for the two-model local policy. In two order-reversed live pairs at 2 requests/s, the combined policy recovered quota-limited requests locally, but its on-time correct response count differed from static cascade by +11 and −2 out of 200.

---

## 1. Introduction

Deploying language models across client devices and cloud data centers exposes a multi-dimensional systems trade-off. Answering a prompt locally on a consumer GPU can use milliwatt-hours of incremental energy and avoids the wide-area network round trip, whereas dispatching every prompt to a large cloud model incurs remote compute emissions, network round-trip delay, and provider rate limits. Conversely, routing all traffic to an edge SLM degrades accuracy on multi-step reasoning, risks slow execution on CPU-bound hardware, and creates head-of-line blocking when a single long generation monopolizes a serial local worker. Because prompt difficulty and output length vary sharply across tasks—from one-word boolean judgments to multi-step mathematical derivations—the preferred tier depends on the quality, latency, and carbon constraints.

We investigate edge–cloud LLM routing through three research questions:

- **RQ1 (Quality and Confidence):** On which task categories do 1.7B–3.8B edge SLMs match a 120B-class cloud model, what is the latency cost of local chain-of-thought reasoning, and how reliably does token log-probability confidence separate correct from incorrect local answers?
- **RQ2 (Device and Network Profiles):** How do edge hardware configurations (native GPU, native CPU, and containerized CPU limits) and access networks (Wi-Fi vs. mobile hotspot) alter end-to-end latency and measured incremental device energy?
- **RQ3 (Routing, Specialization, and Load Dynamics):** How effectively can task gates, confidence cascades, dual-model edge specialization, and runtime queue/quota signals preserve answer quality and deadline goodput while minimizing cloud usage and carbon?

Because cloud inference energy cannot be metered directly from the client and lifecycle boundaries strongly influence sustainability claims, we further isolate **Carbon Emissions Accounting and Sensitivity Analysis** in a dedicated section (Section 7), examining operational vs. embodied hardware emissions, hourly regional grid intensity, cloud energy bounds, and the carbon–delay product (`tCDP`). All policies are implemented in a Go HTTP routing gateway paired with an open-loop load generator, with full request traces and power logs archived in the repository.

---

## 2. Related Work

**Cost- and Quality-Aware LLM Routing.** FrugalGPT [1] introduces sequential LLM cascades and scoring functions to cut monetary API spend while preserving accuracy, and RouteLLM [2] trains preference-based routers to select between strong and weak models per query. Rather than relying on an auxiliary neural router, our system pairs interpretable task gates with training-fold log-probability thresholds and dual-SLM task specialization, allowing us to isolate how task capability gaps, confidence calibration, and runtime queueing drive end-to-end performance. Recent energy–accuracy characterizations of LLM inference [7] similarly motivate evaluating answer quality jointly with hardware resource consumption rather than accuracy alone.

**Sustainable Computing Boundaries and Metrics.** Our carbon methodology draws directly on systems sustainability literature. Kopczyk and Chandra [3] demonstrate that regional electricity mixes and operational-versus-embodied trade-offs can shift sustainability comparisons across storage tiers; we apply analogous grid-intensity sensitivity to edge inference. Golden et al. [4] propose the total carbon–delay product (`tCDP`) to capture joint emissions and latency trade-offs in wafer-scale hardware, which we adapt to per-request inference routing. Following Bashir et al. [5], who highlight the pitfalls of arbitrarily amortizing one-time model training emissions into per-inference footprints, we restrict our boundary to inference execution and treat client/server hardware manufacturing as an explicit sensitivity layer. Finally, Murillo et al. [6] analyze end-to-end client, network, and data-center energy in streaming workloads; we incorporate separate Wi-Fi and cellular network energy terms to test whether payload transmission meaningfully affects LLM routing.

---

## 3. System Architecture and Methodology

### 3.1 Gateway Architecture and Routing Policies

Our Go gateway exposes an OpenAI-compatible `/v1/chat/completions` endpoint in front of local Ollama instances and Groq's `openai/gpt-oss-120b` cloud API (Figure 1), integrating carbon-aware backend selection from our `Load-Balancer` module. For each incoming request, the gateway evaluates a configured routing policy:

1. **Baselines (`always-local`, `always-cloud`, `oracle`):** Route every request to the edge SLM or to the cloud, whereas the offline `oracle` routes locally whenever the SLM's answer is correct and otherwise calls the cloud (establishing an idealized single-call upper bound).
2. **Task Gates (`task-rule`, `fit-rule`):** Route solely by task label. The original `task-rule` keeps `yesno` and `extract` local and sends `classify` and `math` to the cloud; `fit-rule` learns per model on each training fold which two tasks exhibit the smallest accuracy gap against the cloud, preserving an exact 50% local share.
3. **Confidence Cascades (`cascade`, `rule+cascade`):** `cascade` runs the local SLM first and retains its reply if the arithmetic mean of generated token log-probabilities meets a task-specific threshold; otherwise it escalates the prompt to the cloud, paying the latency and energy of both tiers sequentially. `rule+cascade` sends weak tasks directly to the cloud and applies confidence cascading only to the locally assigned tasks.
4. **Dual-Model Specialization (`Multi-*`):** Using `-task-config`, the gateway binds each task to the stronger of two co-resident local SLMs before applying pure-local execution, `fit-rule`, `cascade`, or `rule+cascade`.
5. **Runtime Queue and Quota Adaptation (`-queue-spill`, `-quota-fallback`):** Under concurrent load, `-queue-spill` tracks outstanding local work and spills local-bound requests directly to the cloud when predicted queueing plus service time would breach the request deadline. Conversely, `-quota-fallback` detects cloud HTTP 429 responses, enters a cooldown window (honoring `Retry-After` or a 3 s nominal backoff), and either reuses an already-computed cascade local draft or falls back to local inference when time permits.

![Gateway flow](result/02_system_flow.png)

*Figure 1. Edge–cloud Go routing gateway, policy decision flow, and hardware/network measurement points.*

### 3.2 Workloads, Scoring, and Validation Protocol

Our primary benchmark comprises 400 prompts—100 each from **BoolQ** (`yesno`), **AG News** (`classify`), **SQuAD** (`extract`), and **GSM8K** (`math`) [10–13]—evaluated at temperature 0 for determinism. `yesno`, `classify`, and `math` use normalized exact match or final numeric extraction, counting malformed outputs as incorrect. Because extractive answers often paraphrase reference spans, SQuAD is scored both via continuous token F1 and via binary correctness from an LLM judge (`gpt-oss-20b`), cross-checked against an independent `qwen3-27b` judge. Primary RQ1 and RQ3 replays use `gpt-oss-20b` judge labels for extraction, whereas live gateway checks and metric-aligned holdout comparisons use token F1 (with F1 $\ge 0.5$ counting as correct in binary deadline tests).

To prevent threshold or rule overfitting, offline routing replays use **50 repetitions of stratified two-fold cross-validation** (100 held-out evaluations total). Within each training half (50 prompts per task), `fit-rule` selects the two lowest-gap tasks, specialist policies select the optimal two-model pair and task bindings, and cascade policies choose the lowest log-probability threshold keeping training accuracy within 0.02 of `always-cloud`. Because the original fixed `task-rule` (`yesno` + `extract`) was chosen after inspecting Llama's RQ1 scores, its Llama result is descriptive (in-sample), whereas `fit-rule` and all specialist results are strictly out-of-fold. To verify generalization beyond cross-validation, we additionally sample **200 independent, deduplicated prompts** (50 per task) excluding all normalized matches to RQ1 and load traces, evaluating the frozen parameters trained on the original 400 questions.

Under open-loop Poisson arrivals, latency is measured from each request's scheduled arrival time (2 s deadline for `yesno`, `classify`, and `extract`; 10 s for `math`). Useful throughput is quantified via **goodput**:

$$\text{Goodput} = \frac{\text{On-time and correct responses}}{\text{Total submitted requests}}$$

Late responses and upstream HTTP errors (such as Groq 429 rate limits) remain in the denominator.

### 3.3 Hardware Testbed and Power Instrumentation

All edge experiments run on a Windows laptop equipped with an Intel Core i9-14900HX, an NVIDIA RTX 4060 Laptop GPU (8,188 MiB VRAM), and 32 GB RAM, serving default 4-bit quantized models in Ollama. We evaluate four edge compute profiles across 20 prompts per task (80 back-to-back requests per profile): **Native GPU**, **Native CPU** (`num_gpu=0`), **Docker-Full** (unrestricted CPU container), and **Docker-2CPU** (`--cpus 2 --memory 4g`, 2 threads) representing a constrained edge node. Cloud latency is measured over **home Wi-Fi** (12 ms RTT) and a **mobile phone hotspot** (25 ms RTT).

A background thread samples CPU package power via LibreHardwareMonitor and GPU board power via `nvidia-smi` every 200 ms. After warming the model and averaging quiescent draw over a 30 s window ($P_{\text{idle}}$), incremental per-request device energy (in Wh) is integrated over request duration $[t_0, t_1]$:

$$E_{\text{edge}} = \frac{1}{3600} \int_{t_0}^{t_1} \bigl[P(t) - P_{\text{idle}}\bigr]\,dt$$

In the archived RQ2 profile measurements, runs contaminated by background activity ($P_{\text{idle}} > 30\text{ W}$ native, $> 40\text{ W}$ with Docker Desktop) or container thread misconfiguration were discarded and repeated (`rq2/results/discarded/`).

### 3.4 Hardware and Live-Provider Experiment Inventory

Table 1 distinguishes real model executions from replay and gateway experiments with controlled upstreams. The counts describe logged prompt attempts or condition–prompt results as indicated. Warm-up, retries, and pilot runs are excluded from the table.

The extended Phi/Gemma device profiles were recorded on November 22–23, 2026. The later gateway, residency, and serial energy measurements were recorded on December 5, 2026 (Central time).

| Experiment | Scale | Direct measurements |
|---|---:|---|
| Phi/Gemma device profiles | 8 runs × 80 prompts (638 usable of 640) | CPU/GPU power and service latency on native GPU, native CPU, full Docker, and two-CPU Docker |
| Dual-model RTX 4060 residency | 2 cold loads and 16 warm alternating requests | GPU residency, device VRAM, and model-load times |
| Direct local Phi vs. Phi/Gemma A/B | 192 attempts in four blocks | Per-request latency and dual-component edge energy with bracketing idle windows |
| Injected-delay gateway study | 400 condition–prompt results across 0 and +300 ms | Real request latency and responses, including quota-limited follow-ups |
| Independent benchmark inference | 200 specialist calls, 200 Groq calls, and 400 additional single-model calls | Paired replies on 200 deduplicated prompts, with direct Phi-only and Gemma-only controls |
| Original open-loop load study | 1,600 real requests | Deadline outcomes under local-only and task-rule routing |
| Specialist high-load trace | 800 initial requests and 800 same-session repeat requests | Go gateway routes, deadline goodput, and cloud 429 behavior |
| Serial instrumented specialist comparison | 300 real requests across three policies | End-to-end route, latency, and above-idle edge energy on a new 100-prompt set shared by all three policies |

*Table 1. Inventory of hardware and provider experiments.*

The original held-out replay uses archived model replies to estimate policy trade-offs without fitting on evaluation prompts. The controlled adaptive-routing study issues 4,000 requests through the actual Go gateway to fixture upstreams, with documented timing and quota conditions. Those 4,000 requests are separate from the hardware and provider measurements in Table 1.

---

## 4. RQ1: Answer Quality, Reasoning Overhead, and Confidence

### 4.1 Task Accuracy Across Edge and Cloud Models

Table 2 summarizes accuracy across the four non-thinking local SLMs and Groq's `gpt-oss-120b` cloud model (Figure 2). While the cloud model leads every task (91.5% overall), local competence varies sharply by both task and model family. Every SLM performs well on `extract` (0.93–0.97 judged accuracy) and reasonably on `yesno` (0.78–0.86), where context is supplied directly in the prompt. By contrast, single SLMs struggle on either `classify` or multi-step `math`—and the task-level strengths are complementary: Phi-3.5 mini excels at `math` (0.86) and `yesno` (0.86) but falters on `classify` (0.47), whereas Gemma 2 2B approaches the cloud on `classify` (0.69 vs. 0.75) and `extract` (0.97 vs. 1.00) but drops to 0.57 on `math`.

| Task | Llama 3.2 3B | Qwen3 1.7B (no-think) | Phi-3.5 mini (3.8B) | Gemma 2 2B | Cloud (`gpt-oss-120b`) |
|---|---:|---:|---:|---:|---:|
| Yes/no (BoolQ) | 0.78 | 0.78 | 0.86 | 0.81 | 0.94 |
| Classification (AG News) | 0.55 | 0.36 | 0.47 | 0.69 | 0.75 |
| Extraction (SQuAD, judged) | 0.93 | 0.95 | 0.93 | 0.97 | 1.00 |
| Math (GSM8K) | 0.73 | 0.22 | 0.86 | 0.57 | 0.97 |
| **Overall Mean** | **0.748** | **0.578** | **0.780** | **0.760** | **0.915** |

*Table 2. RQ1 task-level and overall accuracy on 400 benchmark prompts (100 per task).*

![Answer quality by model and task](result/04_rq1_quality_all_models.png)

*Figure 2. RQ1 accuracy across four local SLMs and the cloud baseline (extraction scored by the primary `gpt-oss-20b` judge).*

### 4.2 Confidence Calibration and Judge Reliability

Token log-probability confidence separates correct from wrong answers unevenly across tasks (Figure 3). For Llama 3.2 3B, confidence is a strong failure predictor on `math` (AUROC 0.83) and moderate on `yesno` (0.72) and `classify` (0.66), but near random on `extract` (0.54 against an F1 cutoff); across all tested SLMs, per-task AUROC spans 0.52–0.83. Applying a single global confidence cutoff across tasks would therefore misallocate escalations, motivating task-specific cascade thresholds.

The two extraction judges usually agreed: `gpt-oss-20b` and `qwen3-27b` agreed on **98–99%** of SQuAD replies across every model, yielding Cohen's $\kappa = 0.86$ on Llama, $0.82$ on Qwen (no-think), and $0.85$ on both Phi ($n = 99$, 98% agreement) and Gemma ($n = 99$, 99% agreement). On cloud replies, raw agreement reached 99% ($\kappa = 0.00$ solely because near-100% positive labels degenerate chance correction).

![Task-specific confidence discrimination](result/05_rq1_confidence.png)

*Figure 3. Token log-probability distributions and AUROC across tasks, illustrating why cascade thresholds must be tuned per task.*

### 4.3 Latency Cost of Local Chain-of-Thought (Qwen3 Thinking Mode)

Enabling Qwen3 1.7B's internal reasoning trace (`thinking` on) substantially boosts `classify` accuracy (0.36 $\rightarrow$ 0.78) and `math` accuracy (0.22 $\rightarrow$ 0.65, cutting format/truncation errors from 66 to 29), though verbose outputs reduce `extract` token F1 from 0.555 to 0.444. However, generating long reasoning chains increases median response time across the 400 prompts by **11.2×** (from **0.505 s to 5.655 s**)—stretching `classify` from 0.26 s to 5.70 s and `math` from 3.55 s to 22.45 s. For interactive edge routing, always-on chain-of-thought erodes both the latency and energy advantages of local execution, so subsequent routing experiments use non-thinking SLMs.

---

## 5. RQ2: Device Profiles, Network Conditions, and Edge Energy

Hardware acceleration dictates whether local inference is faster or slower than the cloud (Figure 4). On **Native GPU**, short prompts finish faster locally than over Wi-Fi: Llama answers `yesno` in 0.10 s (`0.0008 Wh`) vs. 0.42 s in the cloud, while long `math` generations take 1.4 s locally (`0.052 Wh`) vs. 0.78 s on Groq's high-throughput cloud backend. Averaged across all four tasks, GPU `always-local` latency is 0.38 s for Gemma, 0.44 s for Llama, and 0.58 s for Phi, compared with 0.50 s for `always-cloud` over Wi-Fi. Switching from Wi-Fi to a **mobile hotspot** adds 0.2–0.3 s to every cloud call (pushing `yesno` to 0.70 s and `math` to 1.01 s), concentrated almost entirely in time-to-first-token (0.41–0.46 s vs. 0.19–0.27 s on Wi-Fi).

Without GPU offload, local latency and device energy rise steeply:

- **Native CPU:** Mean `always-local` latency climbs to 1.8 s (Gemma), 1.9 s (Llama), and 3.0 s (Phi)—slower than the cloud on every policy that touches the edge. Llama's incremental energy rises from 0.0008 to 0.018 Wh on `yesno` and from 0.052 to 0.097 Wh on `math`.
- **Containerized CPU (`Docker-Full` and `Docker-2CPU`):** Unrestricted Docker adds 10–25% time and energy overhead over native CPU (2.2–3.5 s mean latency). Restricting the container to two CPUs (`Docker-2CPU`) lowers instantaneous wattage but stretches execution by 1.6–4× (4.7–7.8 s for `always-local`, up to 12.1 s on Llama `math`), consuming up to **twice the per-request energy** of native CPU (`0.197 Wh` on Llama `math`).

![Latency across device and network profiles](result/07_rq2_latency.png)

*Figure 4. End-to-end response latency across local compute profiles (GPU, CPU, Docker) and cloud access networks (Wi-Fi, hotspot).*

---

## 6. RQ3: Routing Policies and Multi-Model Specialization

### 6.1 Single-Model Edge–Cloud Routing

Table 3 compares single-model routing policies on the GPU/Wi-Fi profile (Figure 5). Across all three SLMs, policy rankings follow a consistent hierarchy:

- **Task-level gating (`task-rule` and `fit-rule`):** Sending `yesno` and `extract` locally while offloading `classify` and `math` (`task-rule`) keeps 50% of traffic on the device, losing 3.8–5.7 accuracy points relative to `always-cloud` while achieving the **lowest mean latency** (0.36 s on Llama) because short tasks avoid network RTT and long math prompts use fast cloud decoding. Fitting the two local tasks per model (`fit-rule`) reveals that optimal rules are model-specific: Gemma chooses `classify` + `extract` in 93% of folds and improves held-out accuracy from **0.875 to 0.890**, whereas Llama and Phi slightly trail the fixed rule (0.849 and 0.870) due to fold-to-fold variance on 50-question training splits.
- **Confidence cascades (`cascade`, `rule+cascade`, and `oracle`):** `rule+cascade` recovers 97.7–98.3% of cloud accuracy (0.894–0.899) while still answering 27–32% of prompts locally. Full `cascade` keeps 48–56% of requests local at 0.875–0.885 accuracy, but sequential retries make it the slowest GPU policy (~0.70 s). Meanwhile, the `oracle` upper bound retains **75–78%** of requests locally at cloud-parity accuracy (0.917–0.927), confirming that noisy token confidence—not local model capability—is the primary bottleneck for cascades.
- **Live Router Verification:** Running 100 mixed prompts live through the router matched offline replay routing decisions on 94–100% of requests for Llama (`rq3/results/live_llama_gpu.md`) and **98–100%** for Gemma (`rq3/results/live_gemma2_gpu.md`).

| Policy | Llama 3.2 3B (Acc / Local) | Phi-3.5 mini (Acc / Local) | Gemma 2 2B (Acc / Local) |
|---|---:|---:|---:|
| Always local | 0.748 / 100% | 0.780 / 100% | 0.760 / 100% |
| Always cloud | 0.915 / 0% | 0.915 / 0% | 0.915 / 0% |
| Fixed task rule | 0.858 / 50% | 0.877 / 50% | 0.875 / 50% |
| Per-model fitted rule | 0.849 / 50% | 0.870 / 50% | 0.890 / 50% |
| Confidence cascade | 0.878 / 48% | 0.875 / 53% | 0.885 / 56% |
| Rule + cascade | 0.895 / 27% | 0.894 / 32% | 0.899 / 30% |
| Oracle (upper bound) | 0.917 / 75% | 0.927 / 78% | 0.927 / 76% |

*Table 3. Single-model routing accuracy and share of prompts retained locally (GPU, Wi-Fi, 50×2-fold cross-validation).*

![Three-model policy comparison](result/09_three_models_policies.png)

*Figure 5. Held-out accuracy versus local retention across Llama 3.2 3B, Phi-3.5 mini, and Gemma 2 2B ([full tables](rq3/results_extra/EXTRA_MODELS_SUMMARY.md)).*

### 6.2 Dual-Model Edge Specialization and GPU Co-Residency

To exploit the complementary strengths observed in RQ1 under a bounded memory budget, we restrict the edge tier to at most two SLMs selected from the four GPU candidates solely on each fold's training split (`rq3/results_specialist/README.md`). Across **all 100 training folds**, the selector chose **Phi-3.5 mini + Gemma 2 2B**, assigning Phi to `math` (100/100 folds) and `yesno` (93/100) and Gemma to `classify` (100/100) and `extract` (89/100):

- **Matched single-model comparisons.** For each routing family, the single-model baseline selects one of the same four candidates using training-fold routed accuracy, then breaks ties by lower estimated carbon and latency. It is evaluated on the identical held-out fold. `Multi-local` reaches 84.05% versus 76.68% for the selected all-local baseline, a gain of **7.37 percentage points** (corrected 95% CI [2.41, 12.33]). `Multi-cascade` scores 87.96% versus 88.18% for the selected single-model cascade (difference −0.22 points, 95% CI [−4.94, 4.51]) while reducing the observed cloud share from 54.67% to 24.88% (difference −29.79 points, 95% CI [−62.87, 3.29]). Its modelled latency is 0.717 s, 43% higher than the operational reference of 0.500 s for always-cloud. `Multi-fit-rule` scores 88.07% versus 88.39% (−0.32 points, 95% CI [−4.15, 3.51]), and `Multi-rule+cascade` scores 89.25% versus 89.85% (−0.60 points, 95% CI [−4.01, 2.81]). These latter intervals include zero. The matched comparisons use the corrected repeated two-fold t interval [15], with 100 paired fold differences and the test/train ratio of 1. [Uncertainty calculations](rq3/results_specialist/uncertainty/README.md)

![Specialist accuracy, carbon, and latency frontiers](rq3/results_specialist/specialist_frontier.png)

*Figure 6. Pareto frontiers comparing dual-model specialist policies (`Phi + Gemma`) against single-model baselines under low and upper cloud-energy scenarios.*

- **Live GPU Co-Residency Verification:** Using an isolated CUDA-enabled Ollama 0.40.18 server (`OLLAMA_MAX_LOADED_MODELS=2`, 4,096-token context, one parallel slot per model; an initial run on a misconfigured local installation without CUDA DLLs fell back to CPU and was excluded from GPU statistics), both Phi-3.5 mini (3,634 MiB) and Gemma 2 2B (1,836 MiB) remained **100% GPU-resident simultaneously**. Post-warmup device memory settled at **5,917 of 8,188 MiB** (+5,902 MiB over idle). Across 16 alternating specialist requests, warm model-load overhead had a median of **5.75 ms** (vs. 1.83–2.61 s on initial cold loads), confirming zero weight eviction (`rq3/results_specialist/README.md#live-gpu-residency`).
- **Direct Local A/B Latency and Energy Test:** In a four-block ABBA serial comparison on the RTX 4060 (48 identical prompts per block, two blocks per policy), `Phi/Gemma` improved full-response p50 from **0.258 s to 0.163 s**, p95 from **4.084 s to 3.253 s**, and above-idle CPU+GPU energy from **77.95 J to 67.12 J per attempt** (paired block savings of 7.73 J and 13.93 J). A matched sensitivity check revealed the mechanism: two `classify` prompts caused Phi to loop or hit token caps across four attempts; excluding both prompts reversed incremental per-attempt energy (67.90 J for Phi vs. 69.61 J for `Phi/Gemma`). Task specialization thus saves edge energy primarily by steering prompts away from a model's pathological failure modes (`rq3/results_specialist/local_ab_completed/README.md`).

### 6.3 Out-of-Sample Generalization on 200 Independent Prompts

Table 4 tests whether rules and thresholds learned on the original 400 prompts generalize to 200 newly drawn, deduplicated prompts executed live through the GPU Go gateway and Groq, using continuous token F1 for extraction across all columns to eliminate judge-versus-F1 scoring shifts (`rq3/results_specialist/holdout/README.md`). On the independent prompts, the frozen `Multi-cascade` scored 85.16% versus 87.13% for `always-cloud` and used the cloud on 26% of requests. A task-stratified paired bootstrap (20,000 resamples) estimated a difference of **−1.96 points** (95% CI [−5.79, 1.81]) and a cloud-use reduction of **74.0 points** (95% CI [68.5, 79.5]). Against `Multi-local`, the same cascade gained **5.39 points** (95% CI [2.00, 8.99]). The comparison with always-cloud does not establish noninferiority. [Paired holdout results](rq3/results_specialist/uncertainty/README.md)

| Policy | Original Cross-Fit (400 Q) | Frozen on Original (In-Sample) | Frozen on Independent (200 Q) | Independent Cloud Share |
|---|---:|---:|---:|---:|
| Multi-local | 80.93% | 81.21% | 79.78% | 0.0% |
| Multi-fit-rule | 84.93% | 85.96% | 84.78% | 50.0% |
| Multi-cascade | 84.79% | 86.21% | 85.16% | 26.0% |
| Multi-rule+cascade | 86.06% | 87.21% | 85.66% | 53.5% |
| Always-cloud | 88.41% | 88.41% | 87.13% | 100.0% |

*Table 4. Metric-aligned specialist scores (continuous token F1 on extraction, exact match on other tasks) on the original 400 prompts vs. 200 unseen, deduplicated prompts.*


**Direct single-model controls on the independent cohort.** We ran both models locally on the same 200 prompts through the Go gateway on the RTX 4060. Phi was preselected as the pure-local reference on the original 400 training prompts. Both single models used zero cloud calls. The observed mixed scores were **75.73% for Phi**, **71.78% for Gemma**, and **79.78% for the previous live specialist run**. The paired specialist difference was **+4.05 percentage points** against Phi (95% CI [−0.49, 8.68]) and **+8.00 points** against Gemma (95% CI [3.50, 12.50]). Phi returned one HTTP failure, scored zero. Recombining the new single-model replies using the frozen task mapping also yields 79.78%, with scores matching the earlier live specialist on 196 of 200 prompts. These separate sessions support a paired quality comparison. The improvement over the training-selected Phi remains uncertain on this cohort. [Direct single-model controls](rq3/results_specialist/holdout/SINGLE_MODEL_BASELINES.md)

### 6.4 End-to-End Gateway Latency and Energy on New Prompts

We ran 100 newly sampled prompts (25 per task) in the same order under three policies: Phi-only local, dual-model local, and the unforced dual-model confidence cascade. We excluded normalized matches to the original 400 prompts, the earlier 200-prompt holdout, and the archived load traces. Each mode used its intended GPU-resident models, a 512-token output cap, a 350 ms inter-request gap, and a separate 30-second pre-run idle measurement. The gateway measured CPU-package and GPU-board energy continuously and integrated each request window above that mode's idle baseline. This measures the edge component only. Section 7 describes the cloud-energy proxy used to estimate total operational carbon.


| Gateway policy | Composite score | Cloud calls | Full-response p50 / p95 | Idle baseline | Mean net edge energy | Estimated operational carbon |
|---|---:|---:|---:|---:|---:|---:|
| Phi-only local | 75.96% | 0/100 | 0.242 / 3.328 s | 49.7 W | 72.62 J | 0.00847 gCO₂e |
| Multi-local | 78.26% | 0/100 | 0.283 / 2.756 s | 55.0 W | 59.05 J | 0.00689 gCO₂e |
| Multi-cascade | 83.26% | 25/100 | 0.322 / 3.379 s | 45.3 W | 76.59 J | 0.02994 gCO₂e |

*Table 5. Real gateway comparison on 100 new prompts per policy. Energy and carbon are per attempt. Edge energy is metered. Carbon uses the measured edge term plus the low cloud-energy estimate for the 25 successful cloud calls.*

Multi-cascade improved the composite score by five percentage points over multi-local and kept 75 of 100 requests on the edge. Multi-local used less measured above-idle edge energy than Phi alone in this run and reduced p95 latency, while its median latency increased. Different idle baselines and one sequential run per policy limit energy attribution. The meter integrates the request window at a nominal 200 ms sampling interval, excluding between-request power and tail energy. All 300 final attempts returned HTTP 200. We excluded an initial cascade pilot in which Groq rejected an Ollama-specific request field and reran the same prompts without that field. [Instrumented requests and power logs](rq3/results_specialist/live_end_to_end/README.md)

---

## 7. Carbon Emissions Accounting and Sensitivity Analysis

Because edge–cloud sustainability claims depend heavily on unobservable provider power, regional grids, and lifecycle boundaries [3, 5], we consolidate all carbon modeling and sensitivity analyses into a unified evaluation.

### 7.1 Accounting Framework and System Boundaries

Per-request operational carbon ($C_{\text{op}}$, in $\text{gCO}_2\text{e}$) combines measured incremental edge energy ($E_{\text{edge}}$) with scenario-modeled cloud energy ($E_{\text{cloud}}$), weighted by their respective grid carbon intensities ($I$, in $\text{gCO}_2\text{e/kWh}$):

$$C_{\text{op}} = \frac{E_{\text{edge}} \cdot I_{\text{edge}} + E_{\text{cloud}} \cdot I_{\text{cloud}}}{1000}$$

In baseline replays, $I_{\text{edge}} = 420\text{ gCO}_2\text{e/kWh}$ (EPA eGRID2023 MROW Midwest subregion) and $I_{\text{cloud}} = 350\text{ gCO}_2\text{e/kWh}$ (U.S. average, as Groq's serving region is undisclosed). Because provider-side energy per query is unknown, we bracket $E_{\text{cloud}}$ between two literature-derived bounds:

- **Low Cloud-Energy Scenario (`0.24 Wh/call`):** A fixed per-prompt proxy matching Google's reported production median for Gemini text prompts [8], yielding $0.084\text{ gCO}_2\text{e}$ of server operational carbon per cloud call.
- **Upper Cloud-Energy Scenario (`83.1 Wh / 1,000 output tokens`):** Derived from an 8×A100 `gpt-oss-120b` single-stream benchmark [9], scaling cloud energy with output length (`~4.3–4.5 gCO₂e/request` for `always-cloud` on our workload mix).

To evaluate broader lifecycle impacts without conflating one-time model training [5], our extended footprint model adds amortized client manufacturing, server manufacturing, and wide-area network transport:

$$C_{\text{total}} = C_{\text{op}} + C_{\text{device,emb}} + C_{\text{cloud,emb}} + C_{\text{network}}$$

Under mid-range assumptions (`rq3/results/rq3_summary.md`), laptop manufacturing ($250\text{ kgCO}_2\text{e}$ over 4 years at 8 active hours/day, or $5.95\text{ mgCO}_2\text{e}$ per active second) is charged across request duration on both local and cloud paths because the client awaits the response either way; server manufacturing ($2{,}500\text{ kgCO}_2\text{e}$ for an 8-GPU server at 6 kW over 5 years, 50% utilization) adds $19\text{ gCO}_2\text{e/kWh}$ of server energy; and network transfer charges $20\text{ kB}$ per cloud call at $0.02\text{ kWh/GB}$ on Wi-Fi ($0.10\text{ kWh/GB}$ on hotspot) [6]. Finally, following Golden et al. [4], we evaluate joint carbon–latency efficiency via the **carbon–delay product**:

$$\text{tCDP} = \overline{C}_{\text{total}} \times \overline{\text{Latency}}$$

### 7.2 Operational Carbon and Upper-Bound Ranking Reversals

Under the **low cloud-energy scenario** on Native GPU, pure-local execution emits just **0.005–0.010 gCO₂e/request** across Gemma (0.005 g), Llama (0.006 g), and Phi (0.010 g)—roughly **9–17× lower** than `always-cloud` (**0.085 gCO₂e/request**; Figure 7). Even on inefficient CPU and `Docker-2CPU` profiles (`0.009–0.031 gCO₂e` for `always-local`), local operational carbon remains well below the low cloud estimate. Consequently, under fixed per-call cloud energy, policy carbon largely follows the share of requests sent to the cloud: `task-rule` (50% cloud) emits **~0.043 gCO₂e/request** across all three SLMs, `Multi-cascade` (24.88% cloud) drops to **0.029 gCO₂e**, and `Multi-local` (0% cloud) emits **0.0078 gCO₂e**.

![Operational carbon across measurement conditions](result/06_rq2_carbon_per_request.png)

*Figure 7. Per-request operational carbon across edge hardware profiles and the low cloud-energy baseline.*

Switching to the **upper token-proportional cloud scenario** dramatically alters policy rankings (`rq3/results/rq3_compare.md`, `rq3/results_specialist/policy_averages.csv`):

1. **Single-Model Reversal:** Because `math` solutions generate the longest outputs, sending all math prompts to the cloud becomes carbon-expensive. On Llama GPU (full lifecycle model), `cascade` retains roughly half of `math` prompts locally and achieves **2.34 gCO₂e/request**, beating `task-rule` (**3.00 gCO₂e/request**) despite making slightly more total cloud calls across shorter tasks.
2. **Dual-specialist upper-scenario result.** At 83.1 Wh per thousand cloud output tokens, `Multi-cascade` is estimated at **1.31 gCO₂e/request** versus **2.94** for the single-model `fit-rule` selected within each training fold, a **55.5%** difference between the estimated means. The paired absolute difference is **−1.63 gCO₂e/request** (corrected 95% CI [−2.51, −0.76]). The policies achieve 87.96% and 88.39% judged accuracy, respectively. This interval quantifies fold variation conditional on the cloud-energy scenario.

### 7.3 Temporal Grid Variation (2024 MISO Hourly Series) and Carbon-Only Collapse

To test whether time-varying grid cleanliness changes routing decisions, we reconstructed all **8,784 hours** of 2024 MISO fuel-mix generation from Form EIA-930 [14] (accounting for EIA's July 2024 wind/solar column split). MISO carbon intensity averaged **445 gCO₂e/kWh** (10th/50th/90th percentiles: **353 / 448 / 528 gCO₂e/kWh**), with a modest diurnal swing from 423 g/kWh (3–4 a.m.) to 472 g/kWh (8–9 p.m.) and seasonal means spanning 371 g/kWh (April) to 526 g/kWh (January) (Figure 8).

![Hourly grid intensity](result/10b_hourly_grid.png)

*Figure 8. Diurnal mean and 10th–90th percentile spread of 2024 MISO carbon intensity (EIA-930) against the static 420 gCO₂e/kWh assumption.*

Replaying policies across all 8,784 hours yields three sustainability takeaways:

- **Insensitivity of Hybrid Policies to Edge Grid Swings:** Replacing the static 420 g/kWh factor with hourly MISO data shifts annual emissions by **at most 1%** for any policy that uses the cloud (and +6% for `always-local`, from 0.0058 to 0.0062 g, reflecting the 445 vs. 420 mean). Even sweeping regional edge grids from solar-rich 163 g/kWh to 445 g/kWh [3] shifts `always-local` by 2.7× (0.0023 $\rightarrow$ 0.0062 g) while changing `task-rule` and `rule+cascade` by under 2%, because cloud emissions dominate hybrid totals.
- **Carbon-Only Routing Collapses Quality:** Because local GPU calls have lower estimated emissions in this scenario at every hour of the year, a purely carbon-minimizing router (static or hourly) routes 100% of traffic locally and collapses accuracy to 0.748 on Llama and 0.578 on Qwen. These results support enforcing a quality constraint before choosing the lowest-carbon eligible tier.
- **When Hourly Grid Intensity Flips Decisions:** Across GPU, native CPU, and `Docker-Full`, the lower-carbon tier never changes with the hour of day. The sole exception occurs on the slowest constrained profile (`Docker-2CPU`, Llama `math` at 0.197 Wh local vs. 0.24 Wh cloud): whenever MISO intensity exceeds **429 gCO₂e/kWh** (**60% of hours in 2024**), offloading math to the cloud becomes both faster, more accurate, *and* lower-carbon—reducing `carbon-aware-hourly` emissions from 0.059 to 0.048 g and lifting accuracy from 0.75 to 0.78.

### 7.4 Embodied Carbon, Network Overhead, and Carbon–Delay Product (`tCDP`)

Table 6 decomposes per-request lifecycle carbon on Llama (GPU, Wi-Fi, low cloud scenario, hourly MISO grid; Figure 9). Hardware manufacturing adds **~42%** to `always-local` (`0.0026 g` laptop amortization atop `0.0062 g` operational, making client embodied carbon 30% of the local total) and **~9%** to `always-cloud` (`0.0030 g` client + `0.0046 g` server embodied). Because text prompts and completions transfer only tens of kilobytes, wide-area **network carbon is under 1%** of cloud request emissions (`0.2%` on Wi-Fi, `0.9%` on mobile hotspot). Including embodied and network terms preserved the policy ranking in this comparison.

| Policy (Llama, GPU, Wi-Fi) | Operational ($\text{gCO}_2\text{e}$) | Laptop Embodied | Cloud Embodied | Network | Total ($\text{gCO}_2\text{e}$) | $\text{tCDP}$ ($\text{gCO}_2\text{e}\cdot\text{s}$) |
|---|---:|---:|---:|---:|---:|---:|
| Always local (74.8% acc) | 0.0062 | 0.0026 | 0.0000 | 0.00000 | **0.0088** | 0.0038 |
| Task rule (85.8% acc) | 0.0425 | 0.0021 | 0.0023 | 0.00009 | **0.0470** | **0.0168** |
| Cascade (87.8% acc) | 0.0498 | 0.0041 | 0.0024 | 0.00009 | **0.0564** | 0.0395 |
| Rule + cascade (89.5% acc) | 0.0620 | 0.0027 | 0.0033 | 0.00013 | **0.0681** | 0.0309 |
| Oracle (91.7% acc) | 0.0259 | 0.0027 | 0.0012 | 0.00004 | **0.0298** | 0.0134 |
| Always cloud (91.5% acc) | 0.0847 | 0.0030 | 0.0046 | 0.00018 | **0.0924** | 0.0462 |

*Table 6. Per-request lifecycle carbon decomposition and total carbon–delay product (`tCDP`) under mid embodied/network assumptions, 2024 hourly MISO edge intensity, and low cloud energy (`rq3/results/rq3_compare.csv`).*

![Embodied and operational carbon components](result/10_rq3_embodied_carbonaware.png)

*Figure 9. Lifecycle carbon breakdown (operational, client/server embodied, and network) alongside accuracy across routing policies ([details](rq3/results/rq3_compare.md)).*

Evaluating joint carbon–latency efficiency via `tCDP` highlights the penalty of sequential escalation. Among deployable quality-aware policies under the low cloud estimate, `task-rule` achieves the best `tCDP` (**0.0168 gCO₂e·s** on Llama, **0.0163** on Qwen), outperforming `rule+cascade` (0.0309), `cascade` (0.0395), and `always-cloud` (0.0462). Under the upper cloud-energy scenario, even though Llama `cascade` emits less carbon than `task-rule` (2.34 vs. 3.00 g), its `tCDP` is **worse** (**1.64 vs. 1.07 gCO₂e·s**) because escalated prompts pay local plus cloud latency sequentially.

---

## 8. Network Latency, Queueing, and Adaptive Load Control

### 8.1 Sensitivity to Cloud Network Delay

Offline sensitivity sweeps adding 0–1 s per cloud call on the GPU profile show that `always-local` overtakes `task-rule` in mean latency at under **+100 ms** of extra cloud delay for Gemma, **+100–300 ms** for Llama, and **+300 ms–1 s** for Phi, while sequential cascades suffer the steepest latency growth (Figure 10).

![Sensitivity to modelled cloud network delay](result/11_network_delay.png)

*Figure 10. Replayed mean latency as additional network delay (0–1 s) is injected per cloud request.*

We validated this effect through the live Go gateway (`-cloud-delay 300ms`, Llama GPU, 100 prompts; Table 7). In the initial session, Groq free-tier limits cut `task-rule` off at 99/100 prompts and `rule+cascade` at 67/100 (retaining only 9 of 25 math prompts). Comparing strictly matched prompts answered in both initial conditions, +300 ms raised mean latency by **+0.137 s** for `task-rule` ($n=99$) and **+0.246 s** for `rule+cascade` ($n=67$). Completing the remaining 34 rate-limited prompts in a follow-up session restored full 100/100 scores (`0.871` and `0.905`); every recovered prompt routed to the cloud, confirming that quota truncation systematically under-samples cloud-heavy prompts (`rq3/results/delay/delay_summary.md`). Because the two sessions differed in idle baseline power (yielding slightly negative net device energy in the follow-up) and the initial cascade log recorded 84 HTTP 200 events for 67 client rows, we omit combined full-cohort carbon for the +300 ms runs.

| Policy | 0 ms Score / Mean Latency | +300 ms Completed Score / Combined Mean Latency | +300 ms Matched $\Delta$ Latency | +300 ms Kept Local |
|---|---:|---:|---:|---:|
| Task rule | 0.871 / 0.37 s | 0.871 / 0.51 s | +0.137 s ($n=99$) | 50% |
| Rule + cascade | 0.905 / 0.48 s | 0.905 / 0.90 s | +0.246 s ($n=67$) | 24% |

*Table 7. Live Go gateway quality and latency on 100 mixed prompts at 0 ms vs. +300 ms injected cloud delay.*

### 8.2 Open-Loop Load, Queueing Bottlenecks, and Adaptive Routing

Single-request benchmarks hide two runtime failure modes that emerge under concurrent open-loop Poisson arrivals (`load/results/load_test_summary.md`, 200 requests per rate, Figure 11):

1. **Local Serial Head-of-Line Blocking:** Under `always-local` (Llama GPU), deadline misses jump non-monotonically to **22%** at 0.5 req/s (44 misses: a 44.27-second math request began a run of 41 consecutive misses, IDs 101-141, and the other misses were IDs 150, 151, and 174) and reach **76%** at 2 req/s (p95 latency **46.1 s**).
2. **Cloud Rate Limiting:** Offloading half the traffic via `task-rule` eliminates local queueing (0% local misses across all rates) and cuts 2 req/s misses to **29%**, but every remaining miss is an upstream Groq **HTTP 429** error (`always-cloud` was omitted because free-tier quotas saturate above 1 req/s).

| Arrival Rate (req/s) | `always-local` Deadline Misses | `always-local` p50 / p95 (s) | `task-rule` Deadline Misses | `task-rule` p50 / p95 (s) |
|---|---:|---:|---:|---:|
| 0.2 | 1.5% | 0.31 / 2.30 | 0.0% | 0.39 / 1.04 |
| 0.5 | 22.0% | 1.09 / 31.80 | 0.0% | 0.36 / 1.03 |
| 1.0 | 3.0% | 0.61 / 2.39 | 6.0% | 0.29 / 0.97 |
| 2.0 | 76.0% | 5.60 / 46.10 | 29.0% | 0.09 / 0.89 |

*Table 8. Open-loop Poisson load test (200 requests per rate; 2 s deadline, 10 s for math).*

![Original open-loop load results](result/12_load_test.png)

*Figure 11. Deadline-miss rates under open-loop Poisson arrivals for `always-local` vs. `task-rule`.*

**Controlled Gateway Ablations.** To isolate how `-queue-spill` and `-quota-fallback` address these two bottlenecks, we replayed all four 200-request Poisson traces through the real Go gateway (configured with the frozen `Phi/Gemma` specialist pair) against deterministic loopback upstreams (`0.12×` scaled durations, one 12 s local extraction straggler per trace, and injected cloud HTTP 429 windows on request IDs 55–83 and 135–154; Table 9, `load/results/adaptive/README.md`). At low-to-moderate load (0.2–0.5 req/s), **429 fallback** dominates, recovering rate-limited cloud calls locally to lift goodput from **123 to 132** and **129–130** (/200). At 2.0 req/s, enabling both signals reduces total deadline misses from **16.5% to 10.5%** (lifting goodput from 118 to 120), while `Queue only` matches that 120/200 goodput at lower estimated carbon per on-time correct answer (**0.05759 vs. 0.06154 gCO₂e**, compared with 0.05647 gCO₂e for static cascade).

| Nominal Rate (req/s) | Static Task Rule | Static Rule + Cascade | Queue Spillover Only | 429 Fallback Only | Combined (`Queue + 429`) |
|---|---:|---:|---:|---:|---:|
| 0.2 | 123 / 200 | 123 / 200 | 123 / 200 | **132 / 200** | **132 / 200** |
| 0.5 | 123 / 200 | 123 / 200 | 123 / 200 | **130 / 200** | 129 / 200 |
| 1.0 | 121 / 200 | 121 / 200 | 121 / 200 | **124 / 200** | 123 / 200 |
| 2.0 | 118 / 200 | 118 / 200 | **120 / 200** | 117 / 200 | **120 / 200** |

*Table 9. On-time correct responses (goodput out of 200) across controlled Go gateway ablations.*

**Live High-Load Verification.** We ran the unscaled 2.0 req/s trace against a warmed Phi/Gemma pair on the RTX 4060 and real Groq. The thresholds, task gate, trace, and deadline rule were held fixed. Static and queue-only ran in the earlier session. The follow-up ran 429-only and queue plus 429 with a 75-second cooldown between them. Table 10 reports one run per configuration.

| Live configuration | On-time correct | Deadline misses | Cloud attempts | Final HTTP 429 | Local fallbacks on time and correct | Queue spills | All-attempt p95 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Static cascade | 122/200 (61.0%) | 55 | 106 | 55 | 0 | 0 | 0.827 s |
| Queue only | 125/200 (62.5%) | 53 | 106 | 53 | 0 | 0 | 0.911 s |
| 429 only | 134/200 (67.0%) | 46 | 70 | 31 | 13 | 0 | 9.729 s |
| Queue + 429 | 141/200 (70.5%) | 39 | 66 | 36 | 25 | 8 | 5.415 s |

*Table 10. Real-time 2.0 req/s trace against Ollama and Groq.*

The combined configuration returned 141 on-time correct answers in its session. The earlier static run returned 122. The combined run logged 25 on-time correct local fallbacks and eight spillovers. Groq rejected 55 of 106 attempted cloud calls (51.9%) in the earlier static run, compared with 19 of 70 (27.1%) and 16 of 66 (24.2%) in the two follow-up runs. The policies also differ in when and how often they contact Groq, particularly during cooldown. These observed rejection rates mix provider conditions with routing behavior. The cross-session goodput difference therefore cannot isolate the effect of adaptive routing. The controlled ablation provides the comparison under fixed upstream conditions. [Live follow-up measurements](load/results/live_quota/README.md)


### 8.3 Same-Session Order-Reversed Replication

We replayed the same 200-request trace four times in a continuous Ollama session using the same Groq account and fixed routing configuration. The order was static, queue + 429, queue + 429, static. Each run started a fresh gateway, warmed both models, and followed a 75-second inter-run cooldown. Reversing the order balances some timing effects while preserving realistic provider conditions.

| Pair and order | Configuration | On-time correct | Deadline misses | Provider 429 / cloud attempts | On-time correct fallbacks | Queue spills | All-attempt p95 |
|---|---|---:|---:|---:|---:|---:|---:|
| 1, first | Static cascade | 124/200 | 54 | 54/106 | 0 | 0 | 0.926 s |
| 1, second | Queue + 429 | 135/200 | 40 | 20/71 | 22 | 13 | 3.023 s |
| 2, first | Queue + 429 | 122/200 | 58 | 17/67 | 18 | 20 | 4.133 s |
| 2, second | Static cascade | 124/200 | 55 | 55/106 | 0 | 0 | 0.944 s |

*Table 11. Order-reversed same-session load comparison at 2.0 req/s. Each row contains 200 requests.*

The paired changes in goodput were **+5.5 percentage points** and **−1.0 percentage point**. The combined mode returned 22 and 18 correct local fallbacks on time, and its all-attempt p95 was higher in both pairs. The observed cloud rejection fractions depend on which calls each policy sends to Groq. Two order-reversed pairs on one trace show that fallback can recover individual requests, while the net goodput benefit varied across runs. [Run logs and paired outcomes](load/results/live_quota_abba/README.md)

---

## 9. Limitations and Conclusion

**Limitations.** Our empirical conclusions are bounded by several design choices. First, our workload weights four public datasets equally on a single RTX 4060 laptop; deployments with longer context windows (which expand KV-cache VRAM beyond our 4,096-token residency test), stricter latency SLAs, or weaker edge SoCs will shift the feasible frontier. Second, while the 200-question holdout confirms generalization to unseen items from the same benchmarks, cross-domain distribution shift and serving-version drift can alter log-probability calibration. Third, controlled load ablations depend on specific straggler and 429 schedules, whereas live runs reflect transient free-tier quotas and exclude whole-chassis wall power (screen, SSD, and chipset). Finally, cloud energy, serving location, and hardware embodied carbon remain scenario-based estimates rather than metered marginal emissions.

**Conclusion.** Edge–cloud routing is most effective when structured around a **quality gate first**, followed by hardware-, latency-, and carbon-aware selection:

1. **Task specialization improves pure-local quality.** Phi-3.5 mini and Gemma 2 2B remained co-resident with 5,917 MiB of total GPU memory in use. The zero-cloud policy reached 84.05% held-out accuracy, 7.37 percentage points above the policy-selected local baseline. On the independent 200-prompt cohort, the cascade retained 74% of prompts locally and scored 1.96 percentage points below the cloud (paired 95% CI [−5.79, 1.81]) under the composite accuracy/F1 metric.
2. **Estimated carbon depends on the comparator and cloud-energy scenario.** In the low cloud-energy replay, multi-cascade used an estimated 0.02887 gCO₂e/request, about 66% below always-cloud (0.08462). Against the training-selected single-model cascade (0.05098), the mean difference was −0.02211 gCO₂e/request (corrected 95% CI [−0.04892, +0.00471]). The interval includes zero. In the upper cloud-energy scenario, multi-cascade's estimated mean operational carbon was 55.5% lower than the training-selected single-model fitted rule. These are different policy comparisons. Hourly MISO variation shifted estimated hybrid carbon by at most 1% under the study's fixed cloud-grid assumption.
3. **Runtime signals address different failure modes.** The same-session repeat recorded 22 and 18 correct on-time local fallbacks, but the combined policy changed goodput by +5.5 and −1.0 percentage points relative to the paired static runs. These results show individual recoveries and variable net benefit on the tested trace. The controlled ablations isolate the mechanisms under fixed quota and queue conditions.

---

## References

1. Chen, L., Zaharia, M., and Zou, J. (2023). *FrugalGPT: How to Use Large Language Models While Reducing Cost and Improving Performance.* [arXiv:2305.05176](https://arxiv.org/abs/2305.05176).
2. Ong, I., Almahairi, A., Wu, V., Chiang, W.-L., Wu, T., Gonzalez, J. E., Kadous, M. W., and Stoica, I. (2024). *RouteLLM: Learning to Route LLMs with Preference Data.* [arXiv:2406.18665](https://arxiv.org/abs/2406.18665).
3. Kopczyk, D., and Chandra, A. (2025). *Re-Evaluating Storage Carbon Emissions in Machine Learning Workloads.* ACM SIGEnergy Energy Informatics Review. [Paper](https://hotcarbon.org/assets/2025/paper-34.pdf).
4. Golden, A., Hsia, S., Sun, F., Acun, B., Hosmer, B., Lee, Y., DeVito, Z., Johnson, J., Wei, G.-Y., Brooks, D., and Wu, C.-J. (2025). *Wafer-Scale Systems: A Carbon Perspective.* ACM SIGEnergy Energy Informatics Review. [DOI](https://doi.org/10.1145/3757892.3757909).
5. Bashir, N., et al. (2026). *Amortizing AI Training Carbon Footprint: Challenges, Limitations, and a Path Forward.* HotCarbon. [Paper](https://hotcarbon.org/assets/2026/paper-86.pdf).
6. Murillo, J., Hanafy, W. A., Irwin, D., Sitaraman, R., and Shenoy, P. (2026). *Go with the Flow: Analyzing the Carbon Footprint of Green Streaming.* ACM e-Energy. [Paper](https://lass.cs.umass.edu/papers/pdf/eenergy26-go_with_flow.pdf).
7. Masthan Ali, S. B., et al. (2026). *Assessing the Sustainability of LLM Inference through Energy-Accuracy Analysis.* ACM e-Energy. [DOI](https://doi.org/10.1145/3744255.3811741).
8. Elsworth, C., et al. (2025). *Measuring the Environmental Impact of Delivering AI at Google Scale.* [arXiv:2508.15734](https://arxiv.org/abs/2508.15734).
9. Luccioni, S. (2025). *The GPT-OSS Models Are Here… and They're Energy-Efficient!* Hugging Face Technical Blog. [Benchmark](https://huggingface.co/blog/sasha/gpt-oss-energy).
10. Clark, C., Lee, K., Chang, M.-W., Kwiatkowski, T., Collins, M., and Toutanova, K. (2019). *BoolQ: Exploring the Surprising Difficulty of Natural Yes/No Questions.* NAACL-HLT. [ACL Anthology](https://aclanthology.org/N19-1300/).
11. Zhang, X., Zhao, J., and LeCun, Y. (2015). *Character-level Convolutional Networks for Text Classification.* NeurIPS. [arXiv:1509.01626](https://arxiv.org/abs/1509.01626).
12. Rajpurkar, P., Zhang, J., Lopyrev, K., and Liang, P. (2016). *SQuAD: 100,000+ Questions for Machine Comprehension of Text.* EMNLP. [ACL Anthology](https://aclanthology.org/D16-1264/).
13. Cobbe, K., Kosaraju, V., Bavarian, M., Chen, M., Jun, H., Kaiser, L., Plappert, M., Tworek, J., Hilton, J., Nakano, R., Hesse, C., and Schulman, J. (2021). *Training Verifiers to Solve Math Word Problems.* [arXiv:2110.14168](https://arxiv.org/abs/2110.14168).
14. U.S. Energy Information Administration (EIA). *Hourly Electric Grid Monitor (Form EIA-930).* [Dataset](https://www.eia.gov/electricity/gridmonitor/).
15. Bouckaert, R. R., and Frank, E. (2004). *Evaluating the Replicability of Significance Tests for Comparing Learning Algorithms.* PAKDD. [Paper](https://ml.cms.waikato.ac.nz/publications/2004/bouckaert-frank.pdf).
