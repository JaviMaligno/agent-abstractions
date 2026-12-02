# Cost per solved task

Runs counted (ok + timeout): 90. Costs are API list prices (data/prices.json) applied to each run's token usage; `cli $` is Claude Code's own total_cost_usd. Definitions: src/aa/cost_summary.py.

## easy

| agent | model | n | success [95% CI] | mean $/run | of which other models | $/solved | $/solved w/o imputation | cost-of-pass (unsolved tasks) | cost-of-pass, solved tasks only | cli $/run | med turns | med tools | med wall s | fresh in | cache write | cache read | output |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| haiku | claude-haiku-5-5 | 5 | 60% [23%, 88%] | 0.0341 | 0.0000 | 0.0568 | 0.0568 | inf (2) | 0.0425 | 0.0402 | 39 | 36 | 587 | 66 | 49,229 | 1,664,615 | 15,114 |
| claude | claude-sonnet-5-5 | 5 | 100% [57%, 100%] | 0.1376 | 0.0000 | 0.1376 | 0.1376 | 0.1376 (0) | 0.1376 | 0.1376 | 8 | 7 | 72 | 19 | 20,598 | 276,326 | 2,749 |
| opus | claude-opus-5-5 | 5 | 100% [57%, 100%] | 0.5101 | 0.0000 | 0.5101 | 0.5101 | 0.5101 (0) | 0.5101 | 0.5101 | 16 | 14 | 311 | 33 | 31,200 | 582,278 | 7,194 |
| codex | gpt-6-luna | 5 | 100% [57%, 100%] | 0.0135 | 0.0000 | 0.0135 | 0.0135 | 0.0135 (0) | 0.0135 | - | 28 | 23 | 131 | 41,182 | 0 | 748,314 | 3,834 |
| terra | gpt-6.1-terra | 5 | 100% [57%, 100%] | 0.0675 | 0.0000 | 0.0675 | 0.0675 | 0.0675 (0) | 0.0675 | - | 23 | 19 | 118 | 28,410 | 0 | 462,771 | 3,188 |
| sol | gpt-6.1-sol | 5 | 100% [57%, 100%] | 0.1433 | 0.0000 | 0.1433 | 0.1433 | 0.1433 (0) | 0.1433 | - | 18 | 15 | 119 | 34,855 | 0 | 376,038 | 3,596 |

Cost-of-pass is inf when a task was never solved; the solved-tasks-only mean averages over different task sets per agent and is not comparable across agents.

## medium

| agent | model | n | success [95% CI] | mean $/run | of which other models | $/solved | $/solved w/o imputation | cost-of-pass (unsolved tasks) | cost-of-pass, solved tasks only | cli $/run | med turns | med tools | med wall s | fresh in | cache write | cache read | output |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| haiku | claude-haiku-5-5 | 5 | 80% [38%, 96%] | 0.0378 | 0.0000 | 0.0473 | 0.0473 | inf (1) | 0.0390 | 0.0390 | 27 | 27 | 668 | 61 | 61,594 | 1,747,158 | 16,041 |
| claude | claude-sonnet-5-5 | 5 | 100% [57%, 100%] | 0.2017 | 0.0000 | 0.2017 | 0.2017 | 0.2017 (0) | 0.2017 | 0.2017 | 13 | 12 | 240 | 27 | 27,224 | 457,936 | 4,700 |
| opus | claude-opus-5-5 | 5 | 80% [38%, 96%] | 0.6879 | 0.0000 | 0.8598 | 0.8598 | inf (1) | 0.6695 | 0.6695 | 22 | 21 | 628 | 44 | 42,155 | 943,195 | 8,090 |
| codex | gpt-6-luna | 5 | 80% [38%, 96%] | 0.0207 | 0.0000 | 0.0258 | 0.0258 | inf (1) | 0.0214 | - | 30 | 26 | 197 | 52,441 | 0 | 1,266,739 | 5,477 |
| terra | gpt-6.1-terra | 5 | 100% [57%, 100%] | 0.1065 | 0.0000 | 0.1065 | 0.1065 | 0.1065 (0) | 0.1065 | - | 28 | 23 | 181 | 35,391 | 0 | 957,926 | 4,648 |
| sol | gpt-6.1-sol | 5 | 100% [57%, 100%] | 0.2687 | 0.0000 | 0.2687 | 0.2687 | 0.2687 (0) | 0.2687 | - | 29 | 25 | 222 | 60,596 | 0 | 815,155 | 6,604 |

Cost-of-pass is inf when a task was never solved; the solved-tasks-only mean averages over different task sets per agent and is not comparable across agents.

## hard

| agent | model | n | success [95% CI] | mean $/run | of which other models | $/solved | $/solved w/o imputation | cost-of-pass (unsolved tasks) | cost-of-pass, solved tasks only | cli $/run | med turns | med tools | med wall s | fresh in | cache write | cache read | output |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| haiku | claude-haiku-5-5 | 5 | 60% [23%, 88%] | 0.0392 | 0.0000 | 0.0654 | 0.0654 | inf (2) | 0.0357 | 0.0392 | 30 | 29 | 829 | 69 | 54,679 | 1,914,830 | 18,246 |
| claude | claude-sonnet-5-5 | 5 | 80% [38%, 96%] | 0.1687 | 0.0000 | 0.2109 | 0.2109 | inf (1) | 0.1651 | 0.1651 | 13 | 12 | 283 | 23 | 25,597 | 368,999 | 2,940 |
| opus | claude-opus-5-5 | 5 | 100% [57%, 100%] | 0.6027 | 0.0000 | 0.6027 | 0.6027 | 0.6027 (0) | 0.6027 | 0.6027 | 18 | 17 | 476 | 36 | 36,828 | 708,104 | 8,316 |
| codex | gpt-6-luna | 5 | 40% [12%, 77%] | 0.0136 | 0.0000 | 0.0339 | 0.0339 | inf (3) | 0.0154 | - | 22 | 19 | 93 | 44,048 | 0 | 733,338 | 3,677 |
| terra | gpt-6.1-terra | 5 | 60% [23%, 88%] | 0.0692 | 0.0000 | 0.1153 | 0.1153 | inf (2) | 0.0660 | - | 21 | 17 | 117 | 29,126 | 0 | 470,938 | 3,305 |
| sol | gpt-6.1-sol | 5 | 80% [38%, 96%] | 0.2471 | 0.0000 | 0.3089 | 0.3089 | inf (1) | 0.2829 | - | 21 | 17 | 121 | 57,283 | 0 | 815,360 | 5,103 |

Cost-of-pass is inf when a task was never solved; the solved-tasks-only mean averages over different task sets per agent and is not comparable across agents.

## all

| agent | model | n | success [95% CI] | mean $/run | of which other models | $/solved | $/solved w/o imputation | cost-of-pass (unsolved tasks) | cost-of-pass, solved tasks only | cli $/run | med turns | med tools | med wall s | fresh in | cache write | cache read | output |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| haiku | claude-haiku-5-5 | 15 | 67% [42%, 85%] | 0.0370 | 0.0000 | 0.0555 | 0.0555 | inf (5) | 0.0390 | 0.0394 | 30 | 29 | 668 | 65 | 55,167 | 1,775,534 | 16,467 |
| claude | claude-sonnet-5-5 | 15 | 93% [70%, 99%] | 0.1693 | 0.0000 | 0.1814 | 0.1814 | inf (1) | 0.1683 | 0.1683 | 11 | 10 | 167 | 23 | 24,473 | 367,754 | 3,463 |
| opus | claude-opus-5-5 | 15 | 93% [70%, 99%] | 0.6002 | 0.0000 | 0.6431 | 0.6431 | inf (1) | 0.5887 | 0.5887 | 18 | 17 | 427 | 38 | 36,728 | 744,526 | 7,867 |
| codex | gpt-6-luna | 15 | 73% [48%, 89%] | 0.0159 | 0.0000 | 0.0217 | 0.0217 | inf (4) | 0.0167 | - | 26 | 23 | 182 | 45,891 | 0 | 916,130 | 4,330 |
| terra | gpt-6.1-terra | 15 | 87% [62%, 96%] | 0.0811 | 0.0000 | 0.0935 | 0.0935 | inf (2) | 0.0822 | - | 25 | 21 | 119 | 30,976 | 0 | 630,545 | 3,713 |
| sol | gpt-6.1-sol | 15 | 93% [70%, 99%] | 0.2197 | 0.0000 | 0.2354 | 0.2354 | inf (1) | 0.2280 | - | 22 | 18 | 159 | 50,911 | 0 | 668,851 | 5,101 |

Cost-of-pass is inf when a task was never solved; the solved-tasks-only mean averages over different task sets per agent and is not comparable across agents.

## Bigger vs smaller model (same CLI)

Ratio = big / small cost per solved task (< 1: the big model is cheaper per solved task). Intervals: bootstrap over tasks.

Undefined draws (neither model solves the resampled tasks) are left out of the interval and counted; `!` marks an interval with more than 5% of them.

| pair | tier | tasks | $/solved ratio [95% CI] (undefined draws) | ratio w/o imputation | success diff [95% CI] | mean $/run ratio | cost-of-pass ratio, tasks both solved (n) | break-even price x | escalate: success | escalate: $/solved | small $/solved | big $/solved |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| haiku->claude | easy | 5 | 2.42 [0.94, 3.55] (0) | 2.42 | +40% [+0%, +80%] | 4.04 | 3.13 (3) | 0.41 | 100% | 0.0919 | 0.0568 | 0.1376 |
| haiku->claude | medium | 5 | 4.27 [2.07, 7.03] (0) | 4.27 | +20% [+0%, +60%] | 5.33 | 5.28 (4) | 0.23 | 100% | 0.0749 | 0.0473 | 0.2017 |
| haiku->claude | hard | 5 | 3.23 [1.04, 6.26] (0) | 3.23 | +20% [+0%, +60%] | 4.30 | 5.10 (3) | 0.31 | 80% | 0.1234 | 0.0654 | 0.2109 |
| haiku->claude | all | 15 | 3.27 [2.19, 4.59] (0) | 3.27 | +27% [+7%, +47%] | 4.57 | 4.53 (10) | 0.31 | 93% | 0.0948 | 0.0555 | 0.1814 |
| haiku->opus | easy | 5 | 8.99 [3.19, 13.43] (0) | 8.99 | +40% [+0%, +80%] | 14.98 | 13.01 (3) | 0.11 | 100% | 0.2125 | 0.0568 | 0.5101 |
| haiku->opus | medium | 5 | 18.19 [9.59, 33.71] (0) | 18.19 | +0% [-60%, +60%] | 18.19 | 20.34 (3) | 0.05 | 100% | 0.2103 | 0.0473 | 0.8598 |
| haiku->opus | hard | 5 | 9.22 [2.42, 20.19] (0) | 9.22 | +40% [+0%, +80%] | 15.37 | 18.10 (3) | 0.11 | 100% | 0.2540 | 0.0654 | 0.6027 |
| haiku->opus | all | 15 | 11.58 [7.34, 16.42] (0) | 11.58 | +27% [+0%, +53%] | 16.21 | 16.72 (9) | 0.09 | 100% | 0.2256 | 0.0555 | 0.6431 |
| claude->opus | easy | 5 | 3.71 [3.10, 4.52] (0) | 3.71 | +0% [+0%, +0%] | 3.71 | 3.71 (5) | 0.27 | 100% | 0.1376 | 0.1376 | 0.5101 |
| claude->opus | medium | 5 | 4.26 [2.82, 8.85] (0) | 4.26 | -20% [-60%, +0%] | 3.41 | 3.38 (4) | 0.23 | 100% | 0.2017 | 0.2017 | 0.8598 |
| claude->opus | hard | 5 | 2.86 [1.41, 3.83] (0) | 2.86 | +20% [+0%, +60%] | 3.57 | 3.53 (4) | 0.35 | 100% | 0.3053 | 0.2109 | 0.6027 |
| claude->opus | all | 15 | 3.54 [2.83, 4.43] (0) | 3.54 | +0% [-20%, +20%] | 3.54 | 3.53 (13) | 0.28 | 100% | 0.2149 | 0.1814 | 0.6431 |
| codex->terra | easy | 5 | 4.99 [3.45, 7.92] (0) | 4.99 | +0% [+0%, +0%] | 4.99 | 4.99 (5) | 0.20 | 100% | 0.0135 | 0.0135 | 0.0675 |
| codex->terra | medium | 5 | 4.13 [2.05, 6.96] (0) | 4.13 | +20% [+0%, +60%] | 5.16 | 5.05 (4) | 0.24 | 100% | 0.0406 | 0.0258 | 0.1065 |
| codex->terra | hard | 5 | 3.40 [0.00, 19.13] (0) | 3.40 | +20% [-40%, +80%] | 5.10 | 3.98 (1) | 0.29 | 80% | 0.0712 | 0.0339 | 0.1153 |
| codex->terra | all | 15 | 4.31 [2.68, 6.42] (0) | 4.31 | +13% [-7%, +40%] | 5.09 | 4.89 (10) | 0.23 | 93% | 0.0397 | 0.0217 | 0.0935 |
| codex->sol | easy | 5 | 10.60 [8.99, 13.09] (0) | 10.60 | +0% [+0%, +0%] | 10.60 | 10.60 (5) | 0.09 | 100% | 0.0135 | 0.0135 | 0.1433 |
| codex->sol | medium | 5 | 10.41 [6.11, 15.12] (0) | 10.41 | +20% [+0%, +60%] | 13.01 | 11.96 (4) | 0.10 | 100% | 0.0843 | 0.0258 | 0.2687 |
| codex->sol | hard | 5 | 9.10 [0.00, 33.73] (0) | 9.10 | +40% [-40%, +100%] | 18.20 | 13.74 (1) | 0.11 | 100% | 0.1798 | 0.0339 | 0.3089 |
| codex->sol | all | 15 | 10.85 [7.47, 14.73] (0) | 10.85 | +20% [-7%, +47%] | 13.81 | 11.66 (10) | 0.09 | 100% | 0.0926 | 0.0217 | 0.2354 |
| terra->sol | easy | 5 | 2.12 [1.64, 2.78] (0) | 2.12 | +0% [+0%, +0%] | 2.12 | 2.12 (5) | 0.47 | 100% | 0.0675 | 0.0675 | 0.1433 |
| terra->sol | medium | 5 | 2.52 [2.14, 3.17] (0) | 2.52 | +0% [+0%, +0%] | 2.52 | 2.52 (5) | 0.40 | 100% | 0.1065 | 0.1065 | 0.2687 |
| terra->sol | hard | 5 | 2.68 [0.98, 4.20] (1) | 2.68 | +20% [+0%, +60%] | 3.57 | 3.63 (3) | 0.37 | 80% | 0.2159 | 0.1153 | 0.3089 |
| terra->sol | all | 15 | 2.52 [2.13, 3.00] (0) | 2.52 | +7% [+0%, +20%] | 2.71 | 2.60 (13) | 0.40 | 93% | 0.1238 | 0.0935 | 0.2354 |

### Price sensitivity (big model's price x s)

| pair | tier | list price ratio (in / cache read / out) | s=0.25 | s=0.5 | s=1 | s=2 | s=4 |
|---|---|---|---|---|---|---|---|
| haiku->claude | easy | 20 / 10 / 20 | 0.61 | 1.21 | 2.42 | 4.85 | 9.69 |
| haiku->claude | medium | 20 / 10 / 20 | 1.07 | 2.13 | 4.27 | 8.54 | 17.07 |
| haiku->claude | hard | 20 / 10 / 20 | 0.81 | 1.61 | 3.23 | 6.45 | 12.91 |
| haiku->claude | all | 20 / 10 / 20 | 0.82 | 1.63 | 3.27 | 6.53 | 13.07 |
| haiku->opus | easy | 40 / 20 / 40 | 2.25 | 4.49 | 8.99 | 17.97 | 35.95 |
| haiku->opus | medium | 40 / 20 / 40 | 4.55 | 9.09 | 18.19 | 36.38 | 72.76 |
| haiku->opus | hard | 40 / 20 / 40 | 2.31 | 4.61 | 9.22 | 18.44 | 36.89 |
| haiku->opus | all | 40 / 20 / 40 | 2.89 | 5.79 | 11.58 | 23.16 | 46.31 |
| claude->opus | easy | 2 / 2 / 2 | 0.93 | 1.85 | 3.71 | 7.42 | 14.83 |
| claude->opus | medium | 2 / 2 / 2 | 1.07 | 2.13 | 4.26 | 8.52 | 17.05 |
| claude->opus | hard | 2 / 2 / 2 | 0.71 | 1.43 | 2.86 | 5.72 | 11.43 |
| claude->opus | all | 2 / 2 / 2 | 0.89 | 1.77 | 3.54 | 7.09 | 14.18 |
| codex->terra | easy | 10 / 5 / 10 | 1.25 | 2.50 | 4.99 | 9.98 | 19.97 |
| codex->terra | medium | 10 / 5 / 10 | 1.03 | 2.06 | 4.13 | 8.25 | 16.51 |
| codex->terra | hard | 10 / 5 / 10 | 0.85 | 1.70 | 3.40 | 6.80 | 13.59 |
| codex->terra | all | 10 / 5 / 10 | 1.08 | 2.16 | 4.31 | 8.62 | 17.24 |
| codex->sol | easy | 20 / 10 / 20 | 2.65 | 5.30 | 10.60 | 21.20 | 42.39 |
| codex->sol | medium | 20 / 10 / 20 | 2.60 | 5.21 | 10.41 | 20.82 | 41.65 |
| codex->sol | hard | 20 / 10 / 20 | 2.28 | 4.55 | 9.10 | 18.20 | 36.40 |
| codex->sol | all | 20 / 10 / 20 | 2.71 | 5.42 | 10.85 | 21.69 | 43.39 |
| terra->sol | easy | 2 / 2 / 2 | 0.53 | 1.06 | 2.12 | 4.25 | 8.49 |
| terra->sol | medium | 2 / 2 / 2 | 0.63 | 1.26 | 2.52 | 5.05 | 10.09 |
| terra->sol | hard | 2 / 2 / 2 | 0.67 | 1.34 | 2.68 | 5.36 | 10.71 |
| terra->sol | all | 2 / 2 / 2 | 0.63 | 1.26 | 2.52 | 5.03 | 10.07 |

