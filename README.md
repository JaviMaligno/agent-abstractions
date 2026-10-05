# agent-abstractions

Harness for the experiment "do more abstractions + harsh lint constrain coding
agents?": Claude Code and Codex on real Actual Budget (`packages/loot-core`)
tasks under four conditions (A, A+L, A⁺, A⁺+L).

- Spec: `docs/specs/2026-10-05-agent-abstractions-design.md`
- Plan: `docs/plans/2026-10-05-agent-abstractions-plan.md`

## Setup

```bash
uv venv && uv pip install -e '.[dev]'
uv run pytest                      # harness unit tests
```

Actual needs Node 24.18.1 (its `.nvmrc`) and Yarn 4 via corepack. Put that
Node first on `PATH` (e.g. `nvm use 24.18.1`) before any command that runs
`yarn`.

## Substrate and baseline

```bash
uv run aa substrate fetch          # work/actual-base at substrate/BASE (full history)
(cd work/actual-base && yarn install --immutable)
uv run aa suite baseline           # writes work/baseline-A.json
uv run aa variant build <cond>     # work/variants/<cond>: fresh one-commit repo + patches
```

Each condition's patches (`substrate/patches/`, applied in order) are listed in
`aa.config.CONDITION_PATCHES`. Tests that fail on the untouched base for
environmental reasons are listed in `aa.config.EXCLUDED_TESTS`.
`work/baseline-typecheck.txt` records the base `yarn tsgo -b` error count.

`work/` and `runs/` are gitignored.
