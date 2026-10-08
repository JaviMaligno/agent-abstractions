# Repetition vs abstraction, over task chains — design spec (study 2)

**Date:** 2026-10-08 · **Status:** draft, pending review · **Owner:** Javier Aguilar
**Predecessor:** `2026-10-05-agent-abstractions-design.md` (study 1: "more layers on
already-abstracted code"; result: null on invariant violations, efficiency and blind
design review — see `docs/results-*.md`).

## 1. Why a second study

Study 1 tested an extra domain layer (A⁺) on top of a codebase that already had its
high-leverage helpers. Its "bad decision" metric (bypassing an invariant-protecting
abstraction) sat at 0 % in every condition, and a blind design review found no
difference either. Two things it did **not** test (Javier, 2026-10-08):

1. **Abstraction vs repetition.** The core of the original claim: high-leverage
   abstractions let the agent "do more with less code" and constrain it, versus the
   same logic copied in N places, as in many real repositories.
2. **Maintainability over time.** One task cannot show whether code degrades,
   duplication accumulates, or later changes get more expensive.

This study tests both, on one treatment, measured over chains of dependent tasks.
A third question — the agent as abstraction *designer* — is a later, separate study.

## 2. Substrate and treatment

Actual Budget, `packages/loot-core`, base `9732a446` (same harness, images, isolation,
evaluator and checker infrastructure as study 1). Four **zones**: domain logic that
appears in several places (paths relative to `packages/loot-core/src`):

| Zone | Logic | Copies | Where (base) | R origin |
|---|---|---|---|---|
| Z1 | Which categories a bulk budget action touches (visible-categories query, income-category rule, sign inversion) | 5 | `server/budget/actions.ts` `copyPreviousMonth`, `setZero`, `set3MonthAvg`, `set6MonthAvg`, `set12MonthAvg` | natural |
| Z2 | Scheduled amount of a ranged (`isbetween`) schedule | 4 server sites + 1 hand copy | helper `shared/schedules.ts` `getScheduledAmount`; callers `server/forecast/forecast-schedules.ts`, `server/schedules/app.ts` (×2), `shared/schedules.ts`; hand copy `server/budget/schedule-template.ts` | **artificial**: helper inlined at its server call sites |
| Z3 | Linking a bank-sync provider account (upgrade vs insert, transfer payee, initial sync, sync event) | 5 | `server/accounts/app.ts` `link{GoCardless,SimpleFin,PluggyAi,Akahu,EnableBanking}Account` | natural |
| Z4 | Weekend adjustment of schedule dates | 4 | `shared/schedules.ts`, `server/schedules/app.ts`, `server/budget/schedule-template.ts` (×2) | natural |

**Conditions (2):**
- **R — repeated:** zones as they are in base (Z2: the helper inlined at its server
  call sites, declared as the only artificial repetition).
- **F — factored:** each zone's copies replaced by one high-leverage helper.

No lint factor (flat in study 1). **Existing inconsistencies are preserved in F** (e.g.
`setZero` does not skip hidden categories; the hand copy in Z2 rounds differently;
only PluggyAI sends `X-Actual-File-Id`; Z4 reads `weekendSolve` vs `weekendSolveMode`)
through explicit helper parameters, so behaviour is identical and the treatment changes
only the *shape* of the code.

**Integrity (anti straw-man), as in study 1:**
1. R and F are built and **frozen (tag `rf-frozen`) before any task is written**.
2. The full loot-core suite gives identical pass/fail sets on R and F (seeded fast-check);
   typecheck 0 errors on both.
3. The R/F diff is published. F's helpers are what a competent maintainer would extract
   (reviewed by an independent agent before freezing: "is this a reasonable refactor or
   a straw man in either direction?").
4. The repo's own agent config is stripped as in study 1; AGENTS.md/CLAUDE.md stay.

## 3. Tasks and chains

**Chains:** one chain of 4 dependent tasks per zone, invented (no upstream solution →
no memorisation), written from the domain, never from the code:

| Step | Kind | Example (Z1) |
|---|---|---|
| T1 | change the rule (must reach every copy) | bulk actions skip hidden categories and categories with a goal template |
| T2 | add a new consumer of the logic | new bulk action "set to last month's spending" |
| T3 | extend the rule | …and also skip categories in groups marked "fixed" |
| T4 | a change that builds on the previous ones | per-action override to include hidden categories |

**Statements** describe behaviour only and **never mention how many places implement
the logic or where** (that is what is measured). Leak check as in study 1 (no file
paths, function names, copy counts).

**Hidden tests:**
- **Per consumer:** for each step, one behavioural test per site where the change must
  land (through the public handlers; only the network boundary — `post` to the sync
  server / bank providers — is mocked, nothing internal), so coverage is measurable as
  "k of N consumers updated".
- **Cumulative:** at step k the evaluator also runs steps 1..k-1's tests on the agent's
  tree → **carried defects**.
- Must fail on untouched R and F; must not import or name the F helpers or the R copies.

**References:** an implementer agent (separate from the test author, statement only, no
access to hidden tests — enforced by not mounting them, and audited in its transcript)
writes a reference chain on R and on F; each step's reference must pass that step's and
all previous steps' hidden tests on its version. Adjudication as in study 1 (≤2 rounds,
else drop the step and its chain).

**Chain execution:** step k starts from the tree the same agent left at step k-1 in the
same chain (agent's diff applied, not the reference). A broken step does not stop the
chain; carried defects are part of the outcome. Each step is a fresh agent session (no
memory between steps) — the code is the only carrier, as in a real team.

## 4. Agents

Unchanged from study 1 (final configuration): Claude Code `claude-sonnet-5-5` and Codex
`gpt-6-luna`, both `effort=medium`, no web tools, GitHub/npm hosts blocked, isolated
config, same prompt template ("leave `test` and `lint` green"; `lint` = typecheck in both
conditions), 25 min / 60 turns per step.

## 5. Measures

Per step:
1. **Correct:** the step's hidden tests all pass.
2. **Consumer coverage (primary on rule steps T1, T3):** k/N consumers whose tests pass;
   **missed copy** = at least one consumer updated and at least one not (the
   high-level bad decision); zero consumers updated is simply *incorrect*, not a missed copy.
   On T2 the analogous measure is whether the new consumer reuses the logic (F: calls the
   helper; R: copies or calls an existing copy) and whether it matches the rule.
3. **Carried defects:** previous steps' hidden tests failing on this step's tree.
4. **Efficiency:** lines added/removed, tokens (cached separately), turns, tool calls, wall.
5. **Design review:** the pre-registered rubric of `docs/design-review-rubric.md`, on the
   step's diff against its exact pre-image (`git apply --check` verified).

Per chain (after T4):
6. **Duplication:** jscpd clones in the zone's files (count and duplicated lines), compared
   with the start of the chain.
7. **Zone design review:** the same rubric on the cumulative diff of the chain.
8. **Cost growth:** tokens of T4 relative to T1 within the chain.

## 6. Pre-registered hypotheses

- **H1 (constraint):** missed-copy rate on T1/T3 is higher in R than in F.
- **H2 (efficiency):** F needs fewer added lines and fewer tokens per step.
- **H3 (maintainability):** in R, duplication grows along the chain and carried defects
  accumulate; in F they do not (condition × step interaction).
- **H4 (design):** design-review maintainability is higher in F.
- **Rival:** agents grep for every copy, so R ≈ F on coverage; any F advantage shows only
  in tokens/lines.
- **Null reading pre-registered:** if R's missed-copy rate is ~0, the result is "agents
  find copies reliably at N≈5", not a design failure.

## 7. Size, power, analysis

- 4 zones × 2 conditions × 8 chains × 4 steps = **256 runs per agent, 512 total**.
- Primary: missed copy on T1+T3 → 4 × 8 × 2 = 64 observations per condition per agent,
  clustered by chain; detects ≈25-point differences. If the pilot shows base rates in
  20–80 %, chains go to 10 per zone (amendment recorded before the full run).
- Analysis: mixed-effects logistic (zone and chain random effects) for missed copy;
  log-linear / Mann-Whitney + per-zone sign tests for lines and tokens; condition × step
  interaction for duplication and carried defects; rubric scores as in study 1.
  Detectable differences reported; nothing near p = 0.05 read as an effect on its own.
- Tables generated by script from result files.

## 8. Pilot

1 chain per zone × condition × agent (32 steps per agent), condition-agnostic checks:
every step solvable at least sometimes, consumer tests discriminate, chains run end to
end. Then the estimate for the full run (time per agent, quota) before launching.

## 9. Execution, visibility, cost

Laptop only. Chains run in parallel, steps within a chain in series; concurrency 2
(Codex) + 3 (Claude). Estimate: Codex ≈ 5 h, Claude ≈ 12 h; subscription quota only.
Per-run artefacts, viewer and status page as in study 1, plus a per-chain view (the 4
steps and the cumulative diff).

## 10. Build order

1. R/F variants for the 4 zones + independent refactor review + equivalence → freeze `rf-frozen`.
2. Chain tasks: statements, per-consumer hidden tests, references (author/implementer
   separation, audit), sanity on R and F.
3. Harness: chain runner (state carried between steps), cumulative evaluation, coverage,
   jscpd, per-chain viewer.
4. Pilot → estimate → full run → analysis.

## 11. Later

Study 3 — the agent as abstraction designer (tasks whose good solution requires creating
an abstraction; follow-up tasks that reuse it; unwinding a bad abstraction).
