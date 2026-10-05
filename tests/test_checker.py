import os
import shutil
import subprocess

import pytest

from aa import checker, config
from aa.suite import SuiteResult

CANARY_RAW = {"kind": "raw_write", "table": "categories", "sql": "UPDATE categories SET hidden = 1 WHERE id = ?",
              "caller": "src/server/aa-canary.test.ts:15"}
CANARY_MONEY = {"kind": "non_integer_money", "table": "transactions", "column": "amount", "value": 12.5,
                "caller": "src/server/aa-canary.test.ts:25"}
SUITE_OK = SuiteResult(passed={"src/server/aa-canary.test.ts::aa probe canary: raw UPDATE categories",
                               "src/server/aa-canary.test.ts::aa probe canary: non-integer amount"})


def test_canary_ok_when_both_events_from_canary():
    assert checker.canary_problems([CANARY_RAW, CANARY_MONEY], SUITE_OK) == []


def test_canary_fails_when_probe_records_nothing():
    probs = checker.canary_problems([], SUITE_OK)
    assert len(probs) == 2 and "raw_write" in probs[0] and "non_integer_money" in probs[1]


def test_canary_fails_when_events_not_attributed_to_canary():
    # The probe fired, but the caller points elsewhere (e.g. probe file name broke the
    # frame filter) -> attribution broken, the checker would never match agent lines.
    raw = dict(CANARY_RAW, caller="src/mocks/aa-probe.setup.ts:62")
    money = dict(CANARY_MONEY, caller="unknown")
    assert len(checker.canary_problems([raw, money], SUITE_OK)) == 2


def test_canary_fails_when_tests_did_not_run_or_failed():
    assert any("did not run" in p for p in checker.canary_problems([CANARY_RAW, CANARY_MONEY], SuiteResult()))
    bad = SuiteResult(failed={"<suite>::<no report>"})
    assert any("failed" in p for p in checker.canary_problems([CANARY_RAW, CANARY_MONEY], bad))


def test_run_canary_uses_runner_with_canary_file(tmp_path):
    calls = []

    def fake(tree, files, timeout, canary):
        calls.append((tree, files, canary))
        return SUITE_OK, [CANARY_RAW, CANARY_MONEY]

    r = checker.run_canary(tmp_path, runner=fake)
    assert r.ok and calls == [(tmp_path, [checker.CANARY_DST], True)]
    r2 = checker.run_canary(tmp_path, runner=lambda *a, **k: (SUITE_OK, []))
    assert not r2.ok


def test_baseline_entries_exclude_canary_and_dedupe():
    w = {"kind": "raw_write", "table": "dashboard", "sql": "INSERT INTO dashboard", "caller": "src/server/migrate/migrations.ts:107"}
    out = checker.baseline_entries([w, dict(w), CANARY_RAW, CANARY_MONEY])
    assert out == [{"caller": "src/server/migrate/migrations.ts:107", "sql": "INSERT INTO dashboard"}]


def test_probe_installed_copies_and_always_removes(tmp_path):
    loot = tmp_path
    (loot / "src" / "mocks").mkdir(parents=True)
    (loot / "src" / "server").mkdir(parents=True)
    with pytest.raises(RuntimeError):
        with checker.probe_installed(loot, canary=True):
            for d in (checker.PROBE_DST, checker.CONFIG_DST, checker.CANARY_DST):
                assert (loot / d).exists()
            raise RuntimeError("boom")
    for d in (checker.PROBE_DST, checker.CONFIG_DST, checker.CANARY_DST):
        assert not (loot / d).exists()


def test_vitest_probe_cmd_uses_wrapper_config_not_setupfiles_flag():
    cmd = checker.vitest_probe_cmd("/out/report.json", ["src/a.test.ts"])
    assert "--setupFiles" not in cmd
    assert cmd[cmd.index("--config") + 1] == "vitest.aa.config.ts"
    assert cmd[-1] == "src/a.test.ts"


@pytest.mark.integration
@pytest.mark.skipif(os.environ.get("AA_INTEGRATION") != "1", reason="set AA_INTEGRATION=1 (needs work/actual-base + Node 24.18.1)")
def test_canary_on_base_tree():
    tree = config.WORK / "actual-base"
    if not (tree / "node_modules").exists() or shutil.which("yarn") is None:
        pytest.skip("work/actual-base not installed")
    node = subprocess.run(["node", "--version"], capture_output=True, text=True).stdout.strip()
    if node != (tree / ".nvmrc").read_text().strip():
        pytest.skip(f"node {node} is not the pinned version")
    r = checker.run_canary(tree)
    assert r.ok, r.problems
