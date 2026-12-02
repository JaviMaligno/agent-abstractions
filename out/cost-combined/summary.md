# Cost per solved task: phase 1 and hard arm

Runs counted (ok + timeout): 162. Costs are API list prices (data/prices.json) applied to each run's token usage; `cli $` is Claude Code's own total_cost_usd. Definitions: src/aa/cost_summary.py.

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

## hard-arm

| agent | model | n | success [95% CI] | mean $/run | of which other models | $/solved | $/solved w/o imputation | cost-of-pass (unsolved tasks) | cost-of-pass, solved tasks only | cli $/run | med turns | med tools | med wall s | fresh in | cache write | cache read | output |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| haiku | claude-haiku-5-5 | 12 | 100% [76%, 100%] | 0.0330 | 0.0000 | 0.0330 | 0.0330 | 0.0330 (0) | 0.0330 | 0.0330 | 26 | 25 | 723 | 52 | 53,031 | 1,270,757 | 19,444 |
| claude | claude-sonnet-5-5 | 12 | 67% [39%, 86%] | 0.1799 | 0.0000 | 0.2699 | 0.2699 | 0.3143 (0) | 0.3143 | 0.1799 | 10.5 | 9 | 357 | 26 | 24,756 | 407,182 | 4,014 |
| opus | claude-opus-5-5 | 12 | 100% [76%, 100%] | 0.6563 | 0.0000 | 0.6563 | 0.6563 | 0.6563 (0) | 0.6563 | 0.6563 | 19 | 18 | 530 | 42 | 37,330 | 841,138 | 9,461 |
| codex | gpt-6-luna | 12 | 42% [19%, 68%] | 0.0140 | 0.0000 | 0.0335 | 0.0335 | inf (2) | 0.0148 | - | 21.5 | 17.5 | 148 | 60,099 | 0 | 618,784 | 3,522 |
| terra | gpt-6.1-terra | 12 | 92% [65%, 99%] | 0.0709 | 0.0000 | 0.0774 | 0.0774 | 0.0818 (0) | 0.0818 | - | 22 | 18 | 141 | 29,092 | 0 | 486,485 | 3,504 |
| sol | gpt-6.1-sol | 12 | 92% [65%, 99%] | 0.1795 | 0.0000 | 0.1958 | 0.1958 | 0.2079 (0) | 0.2079 | - | 22.5 | 18.5 | 194 | 40,235 | 0 | 539,531 | 4,507 |

Cost-of-pass is inf when a task was never solved; the solved-tasks-only mean averages over different task sets per agent and is not comparable across agents.

## all

| agent | model | n | success [95% CI] | mean $/run | of which other models | $/solved | $/solved w/o imputation | cost-of-pass (unsolved tasks) | cost-of-pass, solved tasks only | cli $/run | med turns | med tools | med wall s | fresh in | cache write | cache read | output |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| haiku | claude-haiku-5-5 | 27 | 81% [63%, 92%] | 0.0353 | 0.0000 | 0.0433 | 0.0433 | inf (5) | 0.0373 | 0.0364 | 28 | 27 | 668 | 59 | 54,218 | 1,551,189 | 17,790 |
| claude | claude-sonnet-5-5 | 27 | 81% [63%, 92%] | 0.1740 | 0.0000 | 0.2136 | 0.2136 | inf (1) | 0.2008 | 0.1737 | 11 | 10 | 277 | 25 | 24,599 | 385,277 | 3,708 |
| opus | claude-opus-5-5 | 27 | 96% [82%, 99%] | 0.6251 | 0.0000 | 0.6492 | 0.6492 | inf (1) | 0.6037 | 0.6199 | 18 | 17 | 427 | 40 | 36,995 | 787,465 | 8,575 |
| codex | gpt-6-luna | 27 | 59% [41%, 75%] | 0.0150 | 0.0000 | 0.0254 | 0.0254 | inf (6) | 0.0164 | - | 23 | 19 | 152 | 52,205 | 0 | 783,976 | 3,971 |
| terra | gpt-6.1-terra | 27 | 89% [72%, 96%] | 0.0766 | 0.0000 | 0.0861 | 0.0861 | inf (2) | 0.0821 | - | 23 | 19 | 127 | 30,138 | 0 | 566,519 | 3,620 |
| sol | gpt-6.1-sol | 27 | 93% [77%, 98%] | 0.2018 | 0.0000 | 0.2180 | 0.2180 | inf (1) | 0.2235 | - | 22 | 18 | 182 | 46,166 | 0 | 611,375 | 4,837 |

Cost-of-pass is inf when a task was never solved; the solved-tasks-only mean averages over different task sets per agent and is not comparable across agents.

## Bigger vs smaller model (same CLI)

Ratio = big / small cost per solved task (< 1: the big model is cheaper per solved task). Intervals: bootstrap over tasks (chain steps in the hard-arm tier).

Undefined draws (neither model solves the resampled tasks) are left out of the interval and counted; `!` marks an interval with more than 5% of them.

| pair | tier | tasks | $/solved ratio [95% CI] (undefined draws) | ratio w/o imputation | success diff [95% CI] | mean $/run ratio | cost-of-pass ratio, tasks both solved (n) | break-even price x | escalate: success | escalate: $/solved | small $/solved | big $/solved |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| haiku->claude | easy | 5 | 2.42 [0.94, 3.55] (0) | 2.42 | +40% [+0%, +80%] | 4.04 | 3.13 (3) | 0.41 | 100% | 0.0919 | 0.0568 | 0.1376 |
| haiku->claude | medium | 5 | 4.27 [2.07, 7.03] (0) | 4.27 | +20% [+0%, +60%] | 5.33 | 5.28 (4) | 0.23 | 100% | 0.0749 | 0.0473 | 0.2017 |
| haiku->claude | hard | 5 | 3.23 [1.04, 6.26] (0) | 3.23 | +20% [+0%, +60%] | 4.30 | 5.10 (3) | 0.31 | 80% | 0.1234 | 0.0654 | 0.2109 |
| haiku->claude | hard-arm | 4 | 8.17 [5.25, 13.60] (0) | 8.17 | -33% [-58%, -8%] | 5.45 | 9.51 (4) | 0.12 | 100% | 0.0330 | 0.0330 | 0.2699 |
| haiku->claude | all | 19 | 4.94 [3.28, 6.72] (0) | 4.94 | +0% [-21%, +26%] | 4.94 | 5.79 (14) | 0.20 | 96% | 0.0663 | 0.0433 | 0.2136 |
| haiku->opus | easy | 5 | 8.99 [3.19, 13.43] (0) | 8.99 | +40% [+0%, +80%] | 14.98 | 13.01 (3) | 0.11 | 100% | 0.2125 | 0.0568 | 0.5101 |
| haiku->opus | medium | 5 | 18.19 [9.59, 33.71] (0) | 18.19 | +0% [-60%, +60%] | 18.19 | 20.34 (3) | 0.05 | 100% | 0.2103 | 0.0473 | 0.8598 |
| haiku->opus | hard | 5 | 9.22 [2.42, 20.19] (0) | 9.22 | +40% [+0%, +80%] | 15.37 | 18.10 (3) | 0.11 | 100% | 0.2540 | 0.0654 | 0.6027 |
| haiku->opus | hard-arm | 4 | 19.86 [17.62, 22.28] (0) | 19.86 | +0% [+0%, +0%] | 19.86 | 19.86 (4) | 0.05 | 100% | 0.0330 | 0.0330 | 0.6563 |
| haiku->opus | all | 19 | 15.00 [10.96, 18.41] (0) | 15.00 | +15% [+0%, +34%] | 17.73 | 17.63 (13) | 0.07 | 100% | 0.1400 | 0.0433 | 0.6492 |
| claude->opus | easy | 5 | 3.71 [3.10, 4.52] (0) | 3.71 | +0% [+0%, +0%] | 3.71 | 3.71 (5) | 0.27 | 100% | 0.1376 | 0.1376 | 0.5101 |
| claude->opus | medium | 5 | 4.26 [2.82, 8.85] (0) | 4.26 | -20% [-60%, +0%] | 3.41 | 3.38 (4) | 0.23 | 100% | 0.2017 | 0.2017 | 0.8598 |
| claude->opus | hard | 5 | 2.86 [1.41, 3.83] (0) | 2.86 | +20% [+0%, +60%] | 3.57 | 3.53 (4) | 0.35 | 100% | 0.3053 | 0.2109 | 0.6027 |
| claude->opus | hard-arm | 4 | 2.43 [1.60, 3.43] (0) | 2.43 | +33% [+8%, +58%] | 3.65 | 2.09 (4) | 0.41 | 100% | 0.4113 | 0.2699 | 0.6563 |
| claude->opus | all | 19 | 3.04 [2.44, 3.80] (0) | 3.04 | +15% [-4%, +30%] | 3.59 | 3.00 (17) | 0.33 | 100% | 0.3022 | 0.2136 | 0.6492 |
| codex->terra | easy | 5 | 4.99 [3.45, 7.92] (0) | 4.99 | +0% [+0%, +0%] | 4.99 | 4.99 (5) | 0.20 | 100% | 0.0135 | 0.0135 | 0.0675 |
| codex->terra | medium | 5 | 4.13 [2.05, 6.96] (0) | 4.13 | +20% [+0%, +60%] | 5.16 | 5.05 (4) | 0.24 | 100% | 0.0406 | 0.0258 | 0.1065 |
| codex->terra | hard | 5 | 3.40 [0.00, 19.13] (0) | 3.40 | +20% [-40%, +80%] | 5.10 | 3.98 (1) | 0.29 | 80% | 0.0712 | 0.0339 | 0.1153 |
| codex->terra | hard-arm | 4 | 2.31 [0.00, 6.68] (0) | 2.31 | +50% [+0%, +100%] | 5.08 | 6.64 (2) | 0.43 | 100% | 0.0540 | 0.0335 | 0.0774 |
| codex->terra | all | 19 | 3.39 [1.76, 5.71] (0) | 3.39 | +30% [+0%, +58%] | 5.09 | 5.15 (12) | 0.29 | 96% | 0.0463 | 0.0254 | 0.0861 |
| codex->sol | easy | 5 | 10.60 [8.99, 13.09] (0) | 10.60 | +0% [+0%, +0%] | 10.60 | 10.60 (5) | 0.09 | 100% | 0.0135 | 0.0135 | 0.1433 |
| codex->sol | medium | 5 | 10.41 [6.11, 15.12] (0) | 10.41 | +20% [+0%, +60%] | 13.01 | 11.96 (4) | 0.10 | 100% | 0.0843 | 0.0258 | 0.2687 |
| codex->sol | hard | 5 | 9.10 [0.00, 33.73] (0) | 9.10 | +40% [-40%, +100%] | 18.20 | 13.74 (1) | 0.11 | 100% | 0.1798 | 0.0339 | 0.3089 |
| codex->sol | hard-arm | 4 | 5.85 [0.00, 12.28] (0) | 5.85 | +50% [+17%, +83%] | 12.86 | 11.40 (2) | 0.17 | 92% | 0.1359 | 0.0335 | 0.1958 |
| codex->sol | all | 19 | 8.59 [5.08, 12.60] (0) | 8.59 | +33% [+9%, +57%] | 13.42 | 11.62 (12) | 0.12 | 96% | 0.1109 | 0.0254 | 0.2180 |
| terra->sol | easy | 5 | 2.12 [1.64, 2.78] (0) | 2.12 | +0% [+0%, +0%] | 2.12 | 2.12 (5) | 0.47 | 100% | 0.0675 | 0.0675 | 0.1433 |
| terra->sol | medium | 5 | 2.52 [2.14, 3.17] (0) | 2.52 | +0% [+0%, +0%] | 2.52 | 2.52 (5) | 0.40 | 100% | 0.1065 | 0.1065 | 0.2687 |
| terra->sol | hard | 5 | 2.68 [0.98, 4.20] (1) | 2.68 | +20% [+0%, +60%] | 3.57 | 3.63 (3) | 0.37 | 80% | 0.2159 | 0.1153 | 0.3089 |
| terra->sol | hard-arm | 4 | 2.53 [1.67, 4.35] (0) | 2.53 | +0% [-25%, +25%] | 2.53 | 2.54 (4) | 0.40 | 100% | 0.0884 | 0.0774 | 0.1958 |
| terra->sol | all | 19 | 2.53 [2.05, 3.17] (0) | 2.53 | +4% [-8%, +17%] | 2.64 | 2.59 (17) | 0.40 | 96% | 0.1075 | 0.0861 | 0.2180 |

### Price sensitivity (big model's price x s)

| pair | tier | list price ratio (in / cache read / out) | s=0.25 | s=0.5 | s=1 | s=2 | s=4 |
|---|---|---|---|---|---|---|---|
| haiku->claude | easy | 20 / 10 / 20 | 0.61 | 1.21 | 2.42 | 4.85 | 9.69 |
| haiku->claude | medium | 20 / 10 / 20 | 1.07 | 2.13 | 4.27 | 8.54 | 17.07 |
| haiku->claude | hard | 20 / 10 / 20 | 0.81 | 1.61 | 3.23 | 6.45 | 12.91 |
| haiku->claude | hard-arm | 20 / 10 / 20 | 2.04 | 4.08 | 8.17 | 16.34 | 32.67 |
| haiku->claude | all | 20 / 10 / 20 | 1.23 | 2.47 | 4.94 | 9.87 | 19.75 |
| haiku->opus | easy | 40 / 20 / 40 | 2.25 | 4.49 | 8.99 | 17.97 | 35.95 |
| haiku->opus | medium | 40 / 20 / 40 | 4.55 | 9.09 | 18.19 | 36.38 | 72.76 |
| haiku->opus | hard | 40 / 20 / 40 | 2.31 | 4.61 | 9.22 | 18.44 | 36.89 |
| haiku->opus | hard-arm | 40 / 20 / 40 | 4.97 | 9.93 | 19.86 | 39.72 | 79.45 |
| haiku->opus | all | 40 / 20 / 40 | 3.75 | 7.50 | 15.00 | 30.01 | 60.01 |
| claude->opus | easy | 2 / 2 / 2 | 0.93 | 1.85 | 3.71 | 7.42 | 14.83 |
| claude->opus | medium | 2 / 2 / 2 | 1.07 | 2.13 | 4.26 | 8.52 | 17.05 |
| claude->opus | hard | 2 / 2 / 2 | 0.71 | 1.43 | 2.86 | 5.72 | 11.43 |
| claude->opus | hard-arm | 2 / 2 / 2 | 0.61 | 1.22 | 2.43 | 4.86 | 9.73 |
| claude->opus | all | 2 / 2 / 2 | 0.76 | 1.52 | 3.04 | 6.08 | 12.16 |
| codex->terra | easy | 10 / 5 / 10 | 1.25 | 2.50 | 4.99 | 9.98 | 19.97 |
| codex->terra | medium | 10 / 5 / 10 | 1.03 | 2.06 | 4.13 | 8.25 | 16.51 |
| codex->terra | hard | 10 / 5 / 10 | 0.85 | 1.70 | 3.40 | 6.80 | 13.59 |
| codex->terra | hard-arm | 10 / 5 / 10 | 0.58 | 1.15 | 2.31 | 4.62 | 9.24 |
| codex->terra | all | 10 / 5 / 10 | 0.85 | 1.70 | 3.39 | 6.79 | 13.57 |
| codex->sol | easy | 20 / 10 / 20 | 2.65 | 5.30 | 10.60 | 21.20 | 42.39 |
| codex->sol | medium | 20 / 10 / 20 | 2.60 | 5.21 | 10.41 | 20.82 | 41.65 |
| codex->sol | hard | 20 / 10 / 20 | 2.28 | 4.55 | 9.10 | 18.20 | 36.40 |
| codex->sol | hard-arm | 20 / 10 / 20 | 1.46 | 2.92 | 5.85 | 11.69 | 23.38 |
| codex->sol | all | 20 / 10 / 20 | 2.15 | 4.29 | 8.59 | 17.17 | 34.34 |
| terra->sol | easy | 2 / 2 / 2 | 0.53 | 1.06 | 2.12 | 4.25 | 8.49 |
| terra->sol | medium | 2 / 2 / 2 | 0.63 | 1.26 | 2.52 | 5.05 | 10.09 |
| terra->sol | hard | 2 / 2 / 2 | 0.67 | 1.34 | 2.68 | 5.36 | 10.71 |
| terra->sol | hard-arm | 2 / 2 / 2 | 0.63 | 1.27 | 2.53 | 5.06 | 10.12 |
| terra->sol | all | 2 / 2 / 2 | 0.63 | 1.27 | 2.53 | 5.06 | 10.12 |

