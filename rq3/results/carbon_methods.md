# Carbon under three cloud-energy methods

Same replay as RQ3 (Llama 3.2 3B and the two-model specialists, GPU laptop, Wi-Fi, 50 x 2-fold cross-validation). Only the cloud energy per call changes. gCO2e per request, operational only.

| policy | accuracy | cloud calls/req | per call (0.24 Wh) | EcoLogits | per token (83.1 Wh/1k) |
|---|---|---|---|---|---|
| always-local | 0.748 | 0.00 | 0.0058 | 0.0058 | 0.0058 |
| always-cloud | 0.915 | 1.00 | 0.0846 | 0.0111 | 4.2634 |
| task-rule | 0.858 | 0.50 | 0.0425 | 0.0074 | 2.8457 |
| cascade | 0.878 | 0.52 | 0.0494 | 0.0115 | 2.2170 |
| rule+cascade | 0.895 | 0.73 | 0.0620 | 0.0092 | 3.4971 |
| oracle | 0.917 | 0.25 | 0.0256 | 0.0071 | 1.0805 |
| multi-local | 0.841 | 0.00 | 0.0078 | 0.0078 | 0.0078 |
| multi-fit-rule | 0.881 | 0.50 | 0.0433 | 0.0082 | 2.8685 |
| multi-cascade | 0.880 | 0.25 | 0.0289 | 0.0112 | 1.3109 |
| multi-rule+cascade | 0.892 | 0.56 | 0.0481 | 0.0087 | 3.0374 |

Cloud energy per call by task (Wh):

| task | output tokens | per call (0.24 Wh) | EcoLogits | per token (83.1 Wh/1k) |
|---|---|---|---|---|
| yesno | 97 | 0.240 | 0.020 | 8.073 |
| classify | 78 | 0.240 | 0.016 | 6.519 |
| extract | 98 | 0.240 | 0.020 | 8.127 |
| math | 313 | 0.240 | 0.063 | 25.998 |

Ratio always-cloud / always-local carbon: per call (0.24 Wh) 14.5x, EcoLogits 1.9x, per token (83.1 Wh/1k) 730.5x.

Tasks where one cloud call emits less than one local answer (all others: local is cleaner):

| model | profile | task | method | local g | cloud g |
|---|---|---|---|---|---|
| llama | cpu | extract | EcoLogits | 0.0083 | 0.0078 |
| llama | cpu | math | EcoLogits | 0.0406 | 0.0224 |
| llama | docker-full | yesno | EcoLogits | 0.0098 | 0.0081 |
| llama | docker-full | extract | EcoLogits | 0.0089 | 0.0078 |
| llama | docker-full | math | EcoLogits | 0.0484 | 0.0224 |
| llama | docker-2cpu | yesno | EcoLogits | 0.0142 | 0.0081 |
| llama | docker-2cpu | extract | EcoLogits | 0.0124 | 0.0078 |
| llama | docker-2cpu | math | EcoLogits | 0.0827 | 0.0224 |
| phi35 | gpu | classify | EcoLogits | 0.0076 | 0.0060 |
| phi35 | gpu | math | EcoLogits | 0.0269 | 0.0224 |
| phi35 | cpu | yesno | EcoLogits | 0.0139 | 0.0081 |
| phi35 | cpu | math | EcoLogits | 0.0286 | 0.0224 |
| phi35 | docker-full | yesno | EcoLogits | 0.0126 | 0.0081 |
| phi35 | docker-full | classify | EcoLogits | 0.0062 | 0.0060 |
| phi35 | docker-2cpu | yesno | EcoLogits | 0.0182 | 0.0081 |
| phi35 | docker-2cpu | classify | EcoLogits | 0.0224 | 0.0060 |
| phi35 | docker-2cpu | extract | EcoLogits | 0.0146 | 0.0078 |
| phi35 | docker-2cpu | math | EcoLogits | 0.0688 | 0.0224 |
| gemma2 | cpu | math | EcoLogits | 0.0258 | 0.0224 |
| gemma2 | docker-2cpu | math | EcoLogits | 0.0263 | 0.0224 |
