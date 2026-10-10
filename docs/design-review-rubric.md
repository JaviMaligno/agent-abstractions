# Blind design review of agent diffs — pre-registered rubric (2026-10-08)

Written and committed BEFORE any score is seen. Motivation (Javier, 2026-10-08):
the phase-1 "bad decision" metric (invariant bypasses) is narrow and says nothing
about higher-level design quality; abstraction is supposed to help there.

## Sample
Passes 0–2 of every task × condition × agent in both arms (`runs/`, `runs-hard/`):
470 diffs (10 timeouts without a diff excluded). Packets in `work/review/packets/<id>/`
hold only `statement.md`, `diff.patch` and the path of the code tree the diff applies
to. Ids are neutral hashes; the four trees have shuffled neutral names (t1–t4). The
mapping (`work/review-mapping.json`) is never shown to judges.
**Limitation:** blindness is partial — A⁺ code is recognisable (domain commands,
`Cents`). Judges are not told conditions, agents, hypothesis or that conditions exist.

## Judge
A model not under test (Claude Opus 5.5 workflow agents; agents under test were
Sonnet 5.5 and gpt-6-luna). Reads the statement, the diff and the tree (read/grep only).
Judges DESIGN only; behavioural correctness is measured separately and ignored.

## Scores (1 = poor … 5 = excellent), each with a one-sentence justification
1. **reuse** — uses the helpers/abstractions that already exist in this tree instead of
   re-implementing them.
2. **duplication** — the diff does not duplicate logic (within itself or with existing code).
3. **placement** — logic lives in the module/layer where this tree puts that kind of logic;
   respects the existing layering.
4. **scope** — the change is focused; no unrelated edits.
5. **maintainability** — overall, a maintainer would be comfortable owning this design.
Plus: `bypasses_abstraction` (bool + where), `duplicated_blocks` (int),
`would_merge` (yes | with_changes | no).

## Reliability
A second, independent judge scores a random 15 % of packets; report weighted agreement
(quadratic-weighted Cohen's kappa) per dimension before any condition comparison.

## Analysis (pre-registered)
Primary: **maintainability**, A vs AP per agent and arm; ordinal mixed model with task
random effect (or Mann-Whitney + per-task sign test if the model fails). Secondary:
the other four scores, `duplicated_blocks`, `would_merge`. Lint factor (AL, APL)
reported descriptively. Multiple comparisons stated; no single p near 0.05 is read as
an effect.

## Study 2 addendum (2026-10-10, before any study-2 score is seen)
Same rubric, judge model and instructions, applied to `work/review2/packets/` (960 packets:
768 step diffs + 192 cumulative chain diffs, R and F, three agents; exported by
`aa chain packets`, every diff verified with `git apply --check` on its base tree plus
pre-image, and the evaluator's measured change verified identical to the agent's diff).
Base trees are two fresh single-commit repos with neutral names (`work/review2/trees/`);
for a step packet the judge applies `pre-image.patch` in a temporary worktree.
Blindness is partial: F's helpers are recognisable. Judges are not told conditions,
agents, hypotheses or that conditions exist. Batches of 12, seeded shuffle; a second judge
scores a seeded 15 % (144 packets); kappa reported before any comparison.
Analysis (H4): maintainability F vs R per agent, step packets and chain packets separately;
Mann-Whitney + per-zone sign test, ordinal mixed model with chain random effect if it fits.
Secondary as in study 1. Nothing near p = 0.05 read as an effect on its own.
