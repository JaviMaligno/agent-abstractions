# Is the bigger model cheaper per solved task? (design, 2026-12-01)

Status: draft, harness implemented on branch `cost-per-task`; no run yet.
Sources: `experiment-data/big-model-cheaper/design.md`, `task-bench-inventory.md` and
`prices.json` (copied to `data/prices.json`).

## Question

What does a real CLI coding agent cost per **solved** task (mean cost per run / success
rate) on the same tasks, by difficulty tier? Price per token says the small model is
cheaper; the hypothesis is that there is a crossover: on easy tasks the small model
wins, on hard ones the big model needs fewer turns, fewer tokens and fewer failures and
ends up cheaper per solved task.

Gap: no published source reports cost per solved task by difficulty tier for Claude
Code and Codex on the same tasks.

## Bench

This repository (Actual Budget, `packages/loot-core`), phase-1 tasks, condition A (no
A+, no lint), hidden vitest tests (correct = report present, every hidden file in it,
>= 1 pass, 0 failures). Tiers from the phase-1 pilot (`docs/pilot-report.md`), where the
hard tier is defined by gpt-6-luna's failures:

| tier | tasks |
|---|---|
| easy | 53dae19f70, 208283a517, issue-1827, issue-6738, 068185751c |
| medium | issue-4280, issue-8856, 81ea158cf6, 93508bc6a3, issue-1331 |
| hard | 35e04473aa, issue-5012, issue-3218, issue-8855, df4dc0d6cc |

Excluded: tasks where Sonnet's pilot median exceeded 15 min (041f9f3b6e, 9788bb123a,
f78a6fa041, issue-8857). Reserve: issue-5694 (Sonnet 921 s, at the limit).

**Main risk: ceiling for the Claude family.** Sonnet solved 3/3 on 19 of 20 pilot tasks.
If the hard tier does not discriminate after the calibration pilot, add the chain steps
Z2-T3/T4 and Z4-T1/T3 started from the reference tree (Sonnet 56-88 %, luna 0-10 %),
then the 12 unpiloted reserve tasks, then CooperBench.

## Arms

Six agents, three per CLI, all at reasoning effort `medium` (study 1's pinned level;
the source design said "each CLI's default", changed so the arms differ only by model):

| agent | CLI | model | input | cache write | cache read | output (USD / M) |
|---|---|---|---|---|---|---|
| haiku | Claude Code | claude-haiku-5-5 | 0.10 | 0.125 (5 min), 0.20 (1 h) | 0.01 | 0.50 |
| claude | Claude Code | claude-sonnet-5-5 | 2.00 | 2.50 (5 min), 4.00 (1 h) | 0.10 | 10.00 |
| opus | Claude Code | claude-opus-5-5 | 4.00 | 5.00 (5 min), 8.00 (1 h) | 0.20 | 20.00 |
| codex | Codex | gpt-6-luna | 0.10 | 0.125 (30 min) | 0.01 | 0.50 |
| terra | Codex | gpt-6.1-terra | 1.00 | 1.25 (30 min) | 0.05 | 5.00 |
| sol | Codex | gpt-6.1-sol | 2.00 | 2.50 (30 min) | 0.10 | 10.00 |

Long-context tiers: Haiku above 100K prompt tokens per request (0.50 / 0.625 / 0.05 /
2.50), the OpenAI models above 272K (luna 0.20 / 0.02 / 0.75, terra 2.00 / 0.10 / 7.50,
sol 4.00 / 0.20 / 15.00 for input / cache read / output). Prices are API list prices
retrieved 2026-12-01 (Anthropic and OpenAI pricing pages), not what the runs cost on the
subscriptions they actually use. The 1-hour cache-write prices are derived (2x input,
Anthropic's multiplier): Claude Code writes 1-hour cache entries.

The agent names `claude` (Sonnet) and `codex` (luna) are kept from studies 1-3;
`config.AGENTS` still lists only claude/codex/haiku, so the older studies' commands and
tables never pick up the new agents (`config.COST_AGENTS` lists the six).

Exploratory analyses on the same runs (no extra cost): the small model with retries
(cost-of-pass), "small first, escalate to the big one on failure", and a price-ratio
sensitivity. Optional after the main run: big model at low effort vs small model at
high effort.

## Per-run measures

`runs-cost/<task>/<agent>/<rep>/result.json`: status (ok / timeout / infra /
setup_error), correct, tokens by billed kind (fresh input, cache write with its 5 min /
1 h split, cache read, output, reasoning inside output), turns, tool calls, wall time,
list-price cost (`aa.cost.cost_usd`) with its per-kind breakdown and the part spent on
models other than the agent's own (Claude Code subagents and helpers), and for Claude
Code the CLI's own `total_cost_usd` next to ours.

Cost accounting (`src/aa/cost.py`): each billed kind at its own price. Long-context
tiers are applied per request where per-request usage exists (Claude Code: the stream's
assistant events give each request's prompt size; the share of each kind in requests
above the threshold is priced at the long tier, totals still come from the `result`
events). `codex exec --json` reports one aggregate usage per run, so Codex is priced at
the short tier throughout (an approximation, a lower bound if any request exceeded
272K; Codex compacts its context well below that in practice).

## Harness changes (done)

1. Agents `opus`, `terra`, `sol` (same flags, no-web switches, effort and parsers as
   their CLI's existing agents).
2. Parsing keeps fresh input, cache writes (5 min / 1 h) and cache reads apart for
   Claude Code plus its `total_cost_usd`, a running total per query() call (the latest
   value, never summed across wake-up results); `result.usage` is the main agent loop
   only, so per-model usage of every call (Task subagents, compaction and other
   helpers) is taken from the results' `modelUsage` (summed
   `model_usage_since_last_result` when every result has it) and each model is priced
   at its own rate; for Codex
   fresh input, cached input, cache writes, output and reasoning. The old normalised
   fields (input incl. cached, cached, output) are unchanged. Unknown event fields are
   ignored and non-numeric counts read as 0.
3. `data/prices.json` and the pure `cost_usd(model, usage)`.
4. Dockerfile CLI pins bumped to the local versions: Claude Code 2.1.333, codex 0.172.0
   (`codex features list` on 0.172.0 still has every feature the no-web switches
   disable). The `cli` stage labels the image with both versions; agent.json records
   the version the image holds (label; the old 2.1.289 / 0.159.3 for an unlabelled
   image built before the bump), and `aa cost run` refuses to start unless `aa-actual:A`
   carries the current pins. Rebuilding any study-1/2/3 image (A, R, F, RC, RG, RL,
   `aa image build`, `images3`) now installs the new CLIs.
5. `aa cost run | evaluate | summary`: condition A, 15-minute wall limit, Claude turn
   limit 60 (a run reaching it is a timeout, a failure, not infra), 2 containers in
   parallel (the Docker VM has ~6 GB), evaluation = the clean hidden-vitest pass only
   (no lint, typecheck or violation probe). Resumable: finished cells are skipped,
   `infra` is retried with backoff. Queue rep-major (every task x agent cell gets rep k
   before any gets rep k+1), tasks interleaved across tiers, agents shuffled per task
   with a fixed seed, so a stop midway leaves balanced cells.

## Summary (`aa cost summary` -> `out/cost/summary.md`, `summary.json`)

Per tier x agent (and all tiers pooled): success rate (Wilson 95 % CI), mean cost per
run, cost per solved task (total cost / solved runs), cost-of-pass (per task, mean cost
/ success rate, averaged over tasks solved at least once, with the count of tasks never
solved), mean Claude Code `total_cost_usd`, median turns, tool calls and wall time, mean
tokens by kind. Runs with status infra or setup_error are not counted; timeouts are
failures whose tokens count, even when their partial diff passes the hidden tests
(`hidden_pass_despite_timeout`). Runs without usage (Codex killed before
`turn.completed`) are never priced at $0: their cost is imputed (the cell's mean
timeout cost, else its highest run cost), every cost figure is also reported without
imputation, and such cells are flagged. Cost-of-pass is infinite when a task was never
solved; the mean over solved tasks only is reported apart and pairs use the tasks both
models solved. Bootstrap draws with an undefined ratio are counted and an interval
with more than 5 % of them is flagged. Costs are recomputed from the stored usage with the current
price table, so a price correction needs no re-evaluation.

Within each CLI family (haiku / Sonnet / Opus; luna / terra / sol), for every
smaller -> bigger pair and tier: ratio of cost per solved task (big / small) and
difference in success rate with percentile bootstrap CIs resampling tasks (2,000
draws); simulated escalation from real runs (small model's rep i, then the big model's
rep i on the same task when it fails); price sensitivity (cost is linear in prices, so
the big model's cost per solved task at price multiplier s is s times its list-price
value; the break-even multiplier is reported).

## Phases

0. Harness (done) + `aa substrate fetch`, `aa variant build A`, `aa image build A` on
   this Mac + one smoke run per arm, which also regenerates the parser fixtures from the
   new CLIs and checks the CLI's `total_cost_usd` against ours.
1. Calibration pilot: 15 tasks x 6 arms x 1 = 90 runs. Checks the ceiling and that the
   hard tier discriminates.
2. Main: 4 more reps (5 per cell), 360 more runs, 450 in total. At a 2-7 min median and
   2 in parallel, roughly 15-25 h of wall clock.

## Free first result (exploratory)

`data/study2-steps.jsonl` and `study3-steps.jsonl`: with an assumed 3x price ratio,
Sonnet is about level with Haiku per solved step; Haiku uses 2.2x the turns and 3.6x
the output. Chained steps (not independent), no cache split. To be redone with the real
price table; exact figures need the transcripts on the other laptop.

## Open issues

- Cache-read prices are settled: Anthropic's published rates (the claude-api reference
  bundled with Claude Code 2.1.333, `shared/prompt-caching.md` and
  `shared/model-migration.md`) give Sonnet 5.5 cache reads at 0.10 / M (0.05x input),
  1-hour writes at 4.00 and 5-minute writes at 2.50, and Opus 5.5 at 0.20 / 8.00 /
  5.00. `data/prices.json` follows them. The mismatch seen in
  `tests/fixtures/claude-stream-ok.jsonl` is in Claude Code 2.1.289's built-in price
  table, which priced Sonnet cache reads at 0.20 / M; do not change prices.json to
  match it (that would double every Claude cache-read cost). At the smoke run on
  2.1.333, check `cli_cost_usd` against `cost_usd` (both now cover every model call and
  take the CLI's running total once).
- The parser fixtures were recorded with Claude Code 2.1.289 and codex 0.159.3; they
  stay until the smoke run records new ones.

## Amendment 2026-12-02: hard arm

**Pilot result (phase 1, 15 tasks x 6 agents x 1 rep = 90 runs, `out/cost/summary.md`).**
The bigger model was never cheaper per solved task, in any tier or family. Pooled
success: Haiku 67 %, Sonnet 93 %, Opus 93 %, luna 73 %, terra 87 %, sol 93 %. Big /
small cost per solved task, pooled over the 15 tasks: Haiku -> Sonnet 3.27 [2.19,
4.59], Haiku -> Opus 11.6, Sonnet -> Opus 3.54, luna -> terra 4.31, luna -> sol 10.9,
terra -> sol 2.52; per tier every point estimate is above 2 (lowest: terra -> sol easy
2.12). The break-even price multiplier (the big model's price at which it would match
the small one per solved task) is 0.05-0.47 everywhere. The phase-1 "hard" tier does
not discriminate enough: the small models fail too rarely (Haiku 3/5, luna 2/5 solved
on it) for fewer failures to pay for a 10-40x price ratio, and the Claude family is at
the ceiling (the main risk named above). As planned under "Bench", the next step is the
chain steps where small models collapse.

**Hard arm design.** Four study-2 chain steps, Z2-T3, Z2-T4, Z4-T1 and Z4-T3 (Sonnet
56-88 %, luna 0-10 % in study 2), each run as a **standalone** task in condition R
(image `aa-actual:R`), `src/aa/cost_hard.py`:

- Starting tree: the R variant plus `reference.R.patch` of every earlier step of the
  zone, applied in chain order (Z2-T3: T1, T2; Z2-T4: T1-T3; Z4-T1: none; Z4-T3: T1,
  T2). Every run of a step starts from the same correct tree, independent of any agent.
  The tree is built by the chain runner's own container script: the reference patches
  are the start bundle a chain with perfect earlier steps would carry
  (`patches/NN-T<i>.patch`, `git apply --3way`), committed into a fresh repository.
  agent.json records the patch list, their sha256 and the start tree id. Enforced:
  the first run of a step that records a start tree pins it
  (`runs-cost-hard/<step>/expected_start_tree`, first writer wins); a later run of that
  step with another start tree is a `setup_error` (the chain runner's rule for a carry
  mismatch). At evaluation, a run whose start tree differs from the one the evaluator
  rebuilt (`tree_check.start` false: the image changed since the run) gets
  `eval_error = start_tree_mismatch`, `correct = null`, and is left out of the
  summary tables; `image_digest` (run) and `eval_image_digest` are both recorded.
  `aa cost evaluate --arm hard` and `aa cost summary --arm hard|both` warn when a step's
  runs recorded more than one start tree (`cost_hard.start_tree_consistency`) or runs
  were voided; the summary lists the warnings at the top.
- Prompt: the one the chain runner gives that step in condition R
  (`runner.render_prompt(step.statement())`), tested to be identical.
- Correctness: the chain evaluator's check for that step (`chain_eval.step_outcome`):
  one seeded clean vitest pass over the hidden tests of steps 1..k with the test infra
  restored from the image; correct = every hidden file of step k in the report, >= 1
  pass, no failure, every `consumers.json` test of step k passing. No lint, typecheck,
  duplication (jscpd) or ratchet. The earlier steps' tests are reported
  (`hidden.carried_detail`) but do not count. A timeout is never correct (as in phase 1;
  `hidden_pass_despite_timeout` flags a passing partial diff).
- Limits and agents: the same six agents at effort medium, Claude turn limit 60, wall
  limit **25 min** (1,500 s; study 2's step limit), 2 containers in parallel, the same
  rep-major interleaved resumable queue (steps interleaved across zones, agents
  shuffled per step with the phase-1 seed).
- Layout and schema: `runs-cost-hard/<step>/<agent>/<rep>/`, the same `result.json`
  schema as phase 1 with `task` = the step id (e.g. `Z2-T3`), `tier` = `hard`,
  `arm` = `hard` (phase-1 results now carry `arm` = `phase1`; older ones without it are
  phase 1).
- CLI: `aa cost run | evaluate | summary --arm phase1|hard` (default `phase1`: the
  pilot's commands, runs dir and output are unchanged). Hard arm defaults:
  `runs-cost-hard/`, `out/cost-hard/`, `--wall-limit-s 1500`; `aa cost run --arm hard`
  refuses an `aa-actual:R` image without the current CLI pins; its `--dry-run` labels
  the steps `hard-arm`, as the summaries do. `--runs-hard` is only accepted with
  `--arm both` (with `--arm hard` the runs dir is `--runs`).
- Summary: the same tables (per agent; big / small pairs with bootstrap over steps;
  escalation; price sensitivity). `aa cost summary --arm both` pools both run trees
  into `out/cost-combined/`, keeping tiers apart: the hard arm's steps are the tier
  `hard-arm` in every summary (never merged with phase 1's `hard`); only `all` pools
  them. The `hard-arm` tier appears in summary.json only when there are hard-arm runs,
  and the `all` rows are dropped only in a report whose single tier is `hard-arm`:
  phase-1 output (full or partial) is unchanged.
- Planned: **3 reps**, 4 steps x 6 agents x 3 = **72 runs**.

Caveats: four steps from two zones only, so the bootstrap over steps has few units;
the steps are standalone here, not chained, so they are not comparable to study 2's
chain success rates (no carried defects, the start tree is always the reference).
