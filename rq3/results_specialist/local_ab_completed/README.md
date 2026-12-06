# Local A/B measurements on the RTX 4060

The client sent 48 identical prompts in the same order in each of four serial blocks. The blocks followed Phi, Phi/Gemma, Phi/Gemma, Phi. Phi handled all tasks in the baseline. The specialist used Phi for yes/no and math and Gemma for classification and extraction. The four tasks contributed 12 prompts each. Each block unloaded previous models, warmed its required models on separate prompts, and verified full GPU residency before and after measurement. Ollama used a 4,096-token context, a 512-token generation cap, and one parallel slot per model. Client latency covers the local HTTP request and full answer. The test called Ollama directly. It measures neither concurrent traffic nor the additional Go gateway path.

CPU package and GPU board power were sampled nominally every 200 ms using LibreHardwareMonitor and nvidia-smi. Background applications were running during the experiment. The power figures cover these two components under those conditions. Incremental energy subtracts the mean of the two 20-second idle windows bracketing each block. The busy window runs from the first request to the last answer. A separate 20-second recovery window captures the power tail. Percentiles use the nearest rank. Latency and energy include all attempts, and HTTP failures are counted explicitly.

| Policy | Requests | HTTP failures | p50 (s) | p95 (s) | Mean idle (W) | Busy incremental (J/request) | With recovery, incremental (J/request) | Busy gross (J/request) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| phi | 96 | 2 | 0.258 | 4.084 | 48.83 | 77.95 | 81.46 | 122.30 |
| specialist | 96 | 0 | 0.163 | 3.253 | 41.53 | 67.12 | 71.51 | 97.75 |

Phi hit the generation cap or token-repeat limit on 4 attempts covering 2 unique classification prompts. As a matched sensitivity check, remove those prompts from both policies. The remaining 92 attempts per policy averaged 67.90 J for Phi and 69.61 J for the specialist above the block idle baselines. This check uses individual request windows and excludes between-request and recovery energy. The complete block comparisons retain every attempt.

## Block checks

| Block | Policy | Idle before (W) | Idle after (W) | Busy time (s) | Gross (J/request) | Incremental (J/request) |
|---:|---|---:|---:|---:|---:|---:|
| 1 | phi | 54.64 | 59.43 | 44.56 | 126.56 | 73.61 |
| 2 | specialist | 47.94 | 38.78 | 35.42 | 97.88 | 65.88 |
| 3 | specialist | 40.08 | 39.33 | 35.37 | 97.62 | 68.36 |
| 4 | phi | 42.30 | 38.96 | 42.23 | 118.04 | 82.29 |

## Within-pair energy differences

The specialist minus Phi difference is calculated within each neighboring pair of blocks.

| Block pair | Busy gross (J/request) | Busy incremental (J/request) | With recovery, incremental (J/request) |
|---|---:|---:|---:|
| 1 and 2 | -28.68 | -7.73 | -6.15 |
| 3 and 4 | -20.42 | -13.93 | -13.73 |

## Observed component minima during idle windows

These sampled minima are descriptive. Baseline subtraction uses each block's idle averages.

| Block | Policy | CPU package min (W) | GPU board min (W) |
|---:|---|---:|---:|
| 1 | phi | 38.70 | 2.32 |
| 2 | specialist | 29.60 | 2.67 |
| 3 | specialist | 28.80 | 2.69 |
| 4 | phi | 26.50 | 2.56 |

## Per-task timings

| Task | Phi p50 (s) | Specialist p50 (s) | Mean paired difference (s) |
|---|---:|---:|---:|
| classify | 0.100 | 0.093 | -0.575 |
| extract | 0.198 | 0.156 | -0.056 |
| math | 1.602 | 1.828 | -0.020 |
| yesno | 0.156 | 0.160 | -0.016 |

The Ollama server was restarted between blocks 2 and 3 after an asynchronous unload interrupted the third block's warm-up. The two completed blocks were retained, and blocks 3 and 4 resumed in the planned order. The sample-gap statistic excludes the restart.

Power trace: 2,289 samples, median gap 0.220 s, largest gap 0.264 s. These are repeated measurements of the same prompts on one laptop.

[Client timings and outputs](requests.csv) · [Block energy](blocks.csv) · [Cumulative power trace](power_samples.csv) · [Component power samples](component_power.csv)
