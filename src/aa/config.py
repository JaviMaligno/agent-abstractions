import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE_COMMIT = (ROOT / "substrate" / "BASE").read_text().strip()
ACTUAL_URL = "https://github.com/actualbudget/actual.git"
CONDITIONS = ("A", "AL", "AP", "APL")
# Patches applied, in order, to build each condition from base.
CONDITION_PATCHES = {
    "A": ("lint-script.patch",),
    "AL": ("lint-script.patch", "lint-a.patch"),
    "AP": ("lint-script.patch", "aplus.patch"),
    "APL": ("lint-script.patch", "aplus.patch", "lint-aplus.patch"),
}
AGENTS = ("claude", "codex")
MODELS = {"claude": "claude-sonnet-5-5", "codex": "gpt-6-luna"}
# Reasoning effort pinned to the same named level for both agents (Javier,
# 2026-10-06): with an empty config Claude Code ran an adaptive low effort
# (median 151 thinking tokens, tests never run) against Codex's ~734.
EFFORT = "medium"
WALL_LIMIT_S = 25 * 60
TURN_LIMIT = 60
CONCURRENCY = 3
PASSES = 4
LOOT = "packages/loot-core"
WORK = ROOT / "work"
# Pilot runs go to a separate tree (AA_RUNS_DIR=runs-pilot) so the runs used to
# select tasks are never reused as experimental passes (that would bias A).
RUNS = ROOT / os.environ.get("AA_RUNS_DIR", "runs")
TASKS = ROOT / "tasks"
PATCHES = ROOT / "substrate" / "patches"
# Tests that fail on the untouched base for environmental reasons; excluded on
# every condition. From `aa suite baseline` (Task 1, Step 7) on base 9732a446 with
# the pinned Node v24.18.1: 1227 passed, 0 failed, 2 skipped -> nothing to exclude.
# The two "charset" failures quoted in the spec only appear on Node 22.x:
#   src/server/transactions/import/parse-file.test.ts::File import handles windows-1252 charset
#   src/server/transactions/import/parse-file.test.ts::File import csv import accepts iso-8859-1 as a windows-1252 alias
# They pass on Node 24, so the suite is run only on the .nvmrc Node
# (aa.suite.node_mismatch) instead of excluding them.
EXCLUDED_TESTS: frozenset[str] = frozenset()
