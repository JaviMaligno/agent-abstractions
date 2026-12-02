# Cost per solved task: hard arm (chain steps from the reference tree)

Runs counted (ok + timeout): 72. Costs are API list prices (data/prices.json) applied to each run's token usage; `cli $` is Claude Code's own total_cost_usd. Definitions: src/aa/cost_summary.py.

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

## Bigger vs smaller model (same CLI)

Ratio = big / small cost per solved task (< 1: the big model is cheaper per solved task). Intervals: bootstrap over tasks (chain steps in the hard-arm tier).

Undefined draws (neither model solves the resampled tasks) are left out of the interval and counted; `!` marks an interval with more than 5% of them.

| pair | tier | tasks | $/solved ratio [95% CI] (undefined draws) | ratio w/o imputation | success diff [95% CI] | mean $/run ratio | cost-of-pass ratio, tasks both solved (n) | break-even price x | escalate: success | escalate: $/solved | small $/solved | big $/solved |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| haiku->claude | hard-arm | 4 | 8.17 [5.25, 13.60] (0) | 8.17 | -33% [-58%, -8%] | 5.45 | 9.51 (4) | 0.12 | 100% | 0.0330 | 0.0330 | 0.2699 |
| haiku->opus | hard-arm | 4 | 19.86 [17.62, 22.28] (0) | 19.86 | +0% [+0%, +0%] | 19.86 | 19.86 (4) | 0.05 | 100% | 0.0330 | 0.0330 | 0.6563 |
| claude->opus | hard-arm | 4 | 2.43 [1.60, 3.43] (0) | 2.43 | +33% [+8%, +58%] | 3.65 | 2.09 (4) | 0.41 | 100% | 0.4113 | 0.2699 | 0.6563 |
| codex->terra | hard-arm | 4 | 2.31 [0.00, 6.68] (0) | 2.31 | +50% [+0%, +100%] | 5.08 | 6.64 (2) | 0.43 | 100% | 0.0540 | 0.0335 | 0.0774 |
| codex->sol | hard-arm | 4 | 5.85 [0.00, 12.28] (0) | 5.85 | +50% [+17%, +83%] | 12.86 | 11.40 (2) | 0.17 | 92% | 0.1359 | 0.0335 | 0.1958 |
| terra->sol | hard-arm | 4 | 2.53 [1.67, 4.35] (0) | 2.53 | +0% [-25%, +25%] | 2.53 | 2.54 (4) | 0.40 | 100% | 0.0884 | 0.0774 | 0.1958 |

### Price sensitivity (big model's price x s)

| pair | tier | list price ratio (in / cache read / out) | s=0.25 | s=0.5 | s=1 | s=2 | s=4 |
|---|---|---|---|---|---|---|---|
| haiku->claude | hard-arm | 20 / 10 / 20 | 2.04 | 4.08 | 8.17 | 16.34 | 32.67 |
| haiku->opus | hard-arm | 40 / 20 / 40 | 4.97 | 9.93 | 19.86 | 39.72 | 79.45 |
| claude->opus | hard-arm | 2 / 2 / 2 | 0.61 | 1.22 | 2.43 | 4.86 | 9.73 |
| codex->terra | hard-arm | 10 / 5 / 10 | 0.58 | 1.15 | 2.31 | 4.62 | 9.24 |
| codex->sol | hard-arm | 20 / 10 / 20 | 1.46 | 2.92 | 5.85 | 11.69 | 23.38 |
| terra->sol | hard-arm | 2 / 2 / 2 | 0.63 | 1.27 | 2.53 | 5.06 | 10.12 |

