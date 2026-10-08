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
