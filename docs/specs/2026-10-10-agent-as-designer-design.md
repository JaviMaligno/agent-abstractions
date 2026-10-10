# The agent as abstraction designer — design spec (study 3)

Date: 2026-10-10. Builds on study 2 (`docs/specs/2026-10-08-repetition-vs-abstraction-design.md`,
results `docs/results-study2.md`).

## 1. Why

Study 2: starting from repeated code (R), agents miss more copies, and — the clearest
effect — they *extend* the repeated pattern (a new copy of a provider function, a fourth
copy of a query) instead of introducing a helper; blind judges score their diffs lower
(Sonnet chain maintainability 2.94 vs 3.56 in F). F's helpers were designed by us.
Study 3 asks whether the agent can be the designer: starting from R, can it be led to
create the abstraction itself, and does an agent-made abstraction pay off downstream
like the human-made one (F)? Two levers, matching the two halves of the original claim
("more abstraction" / "harsh lint rules"): an explicit refactor request, and a
duplication lint that constrains without asking.

## 2. Arms

All arms start from the frozen R variant (tag `rf-frozen`) and run the study-2 chains
Z1–Z4 (T1–T4) unchanged: statements, hidden tests, consumers, evaluator.

| Arm | Change vs R | Steps |
|---|---|---|
| **RC** (refactor first) | step T0 before the chain: consolidate the zone's logic, behaviour unchanged | T0, T1–T4 |
| **RL** (duplication lint) | `yarn lint` also runs a duplication ratchet (§4); statements unchanged | T1–T4 |
| R, F | study-2 runs reused as control and ceiling | — |
| **R-drift** | fresh R runs, 2 chains per zone per agent, to check the reuse of study-2 R | T1–T4 |

## 3. T0 (RC)

- **Statement** per zone, behaviour only, written by an author agent (as study 2) with
  the leak check: it names the behaviour area (e.g. "which categories the month-wide
  budget actions write") and asks for that logic to live in one place with behaviour
  unchanged. It never names files, functions, copy counts or locations.
- **Hidden tests (T0):** (a) the full loot-core suite, seeded, must give the same
  pass set as untouched R; (b) a per-zone *inconsistency* file: one test per preserved
  inconsistency listed in `docs/study2-variants.md` (e.g. `setZero` writes hidden
  categories; Akahu reports only `transactions`). Each must pass on untouched R and F
  (sanity) — consolidating by "fixing" an inconsistency is a behaviour change.
- **T1 starts from the agent's T0 tree** (carried as in study 2).
- **Measures at T0:** correct (a)+(b); **completeness** = share of the zone's copy sites
  (the list in `docs/study2-variants.md`) whose rule goes through one shared definition
  after T0, judged blind (judge gets the site list, the statement and the diff; second
  judge on 25 %, kappa reported); inconsistencies unified (which (b) tests fail);
  jscpd duplicated lines before/after; design review of the T0 diff with the study-1
  rubric, plus one added question for T0 packets only: "compared with a reasonable
  senior design, is the new abstraction's interface right (parameters for the real
  variation, no speculative options)?" (1–5).

## 4. RL duplication lint

- Image `aa-actual:RL` = R + a script `scripts/dup-check.mjs` (loot-core) appended to the
  `lint` script: runs jscpd (pinned, same settings as the evaluator: min-tokens 50) on
  loot-core non-test sources, compares total duplicated lines with a baseline file
  committed in the image (`.dup-baseline.json`, the untouched R value), and fails if the
  total grew, printing each clone not in the baseline (file:lines both sides). It is a
  ratchet: removing other duplication also passes.
- The prompt template is the same as every other arm; the agent learns of the rule only
  by running lint. The repo's AGENTS.md (kept in every variant) tells agents to run
  `yarn lint:fix`, and study 1/2 agents also ran `yarn lint`: the ratchet is wired into
  both scripts. Lint runs per step are counted; if the pilot shows agents rarely run
  lint, that is a finding about RL, not a reason to add a hint.
- **Gaming** (flag, counted as a violation, read in traces): any change to the baseline
  file, the script, the jscpd config or the lint script; clones dodged by cosmetic
  rewrites (judge question on RL packets: "was duplicated logic disguised rather than
  removed?").
- **Measures:** lint run count per step; steps whose final tree fails the ratchet;
  gaming flags; then the chain measures.

## 5. Measures and hypotheses

Per step/chain measures exactly as study 2 (registered missed copy, correct, carried
defects split into never-passed vs regressions, efficiency, jscpd, design review per step
and per chain). Plus T0 measures (§3) and RL measures (§4).

- **H1 (designer):** at T0, agents consolidate most copy sites (completeness ≥ 0.75
  median) without changing behaviour. Reported per agent; no comparison arm.
- **H2 (payoff):** missed-copy rate on T1/T3 is lower in RC than in R and in RL than in R
  (per agent, mixed logistic, zone and chain random effects).
- **H3 (design):** chain-diff maintainability (blind review) is higher in RC and RL than
  in R. Primary for this study, given study 2.
- **H4 (closeness to F):** RC/RL vs F reported descriptively with intervals (no
  equivalence claim at this n).
- **H5 (lint):** RL steps pass the ratchet without gaming in ≥ 90 % of steps.
- **Rival:** agents treat T0 as a cosmetic pass (low completeness) and the RL ratchet as
  noise to route around; RC/RL ≈ R downstream.

## 6. Size, analysis

- RC: 3 agents × 4 zones × 8 chains × 5 steps = 480; RL: × 4 steps = 384; R-drift:
  3 × 4 × 2 × 4 = 96. **960 steps.** Same agents/effort/isolation/limits as study 2
  (Sonnet 5.5, gpt-6-luna, Haiku 5.5; medium; 25 min / 60 turns per step).
- Drift: R-drift vs study-2 R on correct and missed copy per agent (Fisher). If either
  differs at p < 0.05 for an agent, that agent's RC/RL are compared with R-drift only
  (decided now).
- Analysis as study 2: Wilson CIs, mixed-effects logistic, Mann-Whitney + per-zone sign
  tests, kappa before any comparison, nothing near p = 0.05 read as an effect on its own.
  Tables by script only; every anomaly read in traces before interpretation.

## 7. Pilot

1 chain per zone × arm (RC, RL) × agent = 24 chains (108 steps). Checks: T0 sanity
(hidden (a)+(b) pass on R and F, fail on a seeded broken consolidation), the RL ratchet
fires on a copy-based T2 and not on a helper-based one, end-to-end chains, traces of any
0 % or 100 % cell read before the full run. Estimate given again before the full run.

## 8. Build order

1. Inconsistency tests per zone (author agent; sanity on R and F) and T0 statements
   (author agent, leak check); freeze under tag `study3-tasks`.
2. RL image (dup-check script, baseline, lint wiring) with its unit tests.
3. Harness: arms `RC`/`RL`, chains with T0, T0 evaluation (suite equality, inconsistency
   tests, completeness packet), RL measures (lint runs, ratchet, gaming flags).
4. Pilot → report → full run → evaluate → tables → design review (T0 + chains) →
   `docs/results-study3.md`.

## 9. Out of scope

Unwinding a bad abstraction (a misparameterised helper) — kept for later if study 3
shows agents design well.
