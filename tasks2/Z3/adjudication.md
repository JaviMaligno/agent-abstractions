# Z3 adjudication (plan Task 2)

**Date:** 2026-10-08 · **Adjudicator:** adjudicator agent. It authored neither the tests nor the references.
**Verdict:** all 4 steps kept; the chain is kept. **Rounds used:** 0 of 2 (nothing to adjudicate).

## Checks run

Command: `aa chain sanity Z3` (`src/aa/chains.py:sanity`). The machine-readable
output is `tasks2/Z3/sanity_check.json`.

1. **Untouched trees (Review Focus 3).** Each `consumers.json` test was run alone
   (one seeded vitest process, `-t` anchored to that test) on untouched `aa-actual:R`
   and `aa-actual:F` (network off), with every hidden test of the chain staged. Each test
   passes the check only if it is the only test that ran and it failed. Result: **every
   consumer test of every step fails individually on R and on F.**
2. **References, applied cumulatively.** In one container per condition, applied in
   order to the untouched variant: `reference.<cond>.patch` for T1, T2, T3, then T4.
   After each step the check ran `yarn lint`, then `yarn tsgo -b` on the tree as patched,
   then the hidden tests of steps 1..k (seeded, clean; the evaluator's test-status
   logic). Result: **every step passes on R and on F.** Each step's own tests and every
   earlier step's tests pass, with lint and typecheck green.
3. **Implementer audit (substitute).** The implementer transcript was not available to
   the adjudicator, so the check looked instead for hidden-test content in the reference
   patches (`chains.reference_leaks`): files under hidden paths or test files,
   consumers.json test names, and string literals of 12 or more characters from the
   hidden tests on added lines that are neither in the public statements nor already in
   the touched variant files. Result: none. The references touch `server/accounts/app.ts`; T2 also touches `accounts/sync.ts`, `server-config.ts` and `types/models/{fintegra,index}.ts`. No test file and no test name. The only literal matches are benign: `enableBanking`, a provider id already in the variant's `app.ts`, and "a closed account cannot be linked" in a code comment of R T3/T4, which is the title of the T3 statement (public).

## Per step

| Step | Kind | Consumers (N) | Consumer tests | Untouched R/F fail individually | Reference R/F cumulative + lint/typecheck |
|---|---|---|---|---|---|
| T1 | rule | 5 | 5 | pass | pass |
| T2 | consumer | 1 | 1 | pass | pass |
| T3 | rule | 6 | 6 | pass | pass |
| T4 | build | 6 | 6 | pass | pass |

## Notes

- The author's own `sanity.json` (an earlier, independent run of check 1) agrees.
- No test or reference was changed.
