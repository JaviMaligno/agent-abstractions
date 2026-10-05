import json
from pathlib import Path

from aa.memo_probe import (
    MEMORISED_THRESHOLD,
    build_prompt,
    estimate,
    extract_diff,
    mark_memorised,
    run_probe,
    similarity,
)

REF = "+++ b/a.ts\n+  const total = sumAmounts(rows);\n+  return total;\n"


def test_identical_is_one():
    assert similarity(REF, REF) == 1.0


def test_unrelated_is_low():
    assert similarity("+++ b/a.ts\n+  console.log('hi');\n", REF) < 0.2


def test_ignores_removed_lines():
    assert similarity("+++ b/a.ts\n-  const total = sumAmounts(rows);\n", REF) == 0.0


def test_empty_reference_is_zero():
    assert similarity(REF, "") == 0.0
    assert similarity("", "") == 0.0


def test_partial_overlap():
    pred = "+++ b/a.ts\n+  const total = sumAmounts(items);\n"
    # pred {const,total,sumAmounts,items} vs ref {const,total,sumAmounts,rows,return}
    assert similarity(pred, REF) == 3 / 6


def test_string_literals_are_tokens():
    a = "+  fn('ab cd');\n"
    b = "+  fn('ab');\n"
    assert similarity(a, b) == 1 / 3  # {fn,'ab cd'} vs {fn,'ab'}


def test_extract_diff_prefers_fenced_blocks():
    text = "Here it is:\n```diff\n+++ b/a.ts\n+  return total;\n```\n+ not part of diff\n"
    assert extract_diff(text) == "+++ b/a.ts\n+  return total;\n"


def test_extract_diff_falls_back_to_whole_text():
    assert extract_diff(REF) == REF


def test_prompt_contains_statement_and_files():
    p = build_prompt("Budgets should roll over.", ["packages/loot-core/src/a.ts", "packages/loot-core/src/b.ts"])
    assert "actualbudget/actual (packages/loot-core)" in p
    assert "Without access to the repository" in p
    assert "Budgets should roll over." in p
    assert "packages/loot-core/src/a.ts, packages/loot-core/src/b.ts" in p


def test_estimate_mentions_calls():
    s = estimate(10)
    assert "10 tasks x 2 agents = 20 calls" in s


def _task(tasks_dir: Path, tid: str) -> dict:
    d = tasks_dir / tid
    d.mkdir(parents=True)
    (d / "statement.md").write_text(f"statement {tid}\n")
    return {"id": tid, "dir": d, "touched_files": ["packages/loot-core/src/a.ts"]}


def test_run_probe_writes_memo_and_marks_ledger(tmp_path):
    tasks_dir = tmp_path / "tasks"
    t1, t2 = _task(tasks_dir, "t1"), _task(tasks_dir, "t2")
    (tasks_dir / "_ledger.json").write_text(json.dumps({"t1": {"status": "kept"}, "t2": {"status": "kept"}}))
    refs = {"t1": REF, "t2": REF}
    seen_prompts = []

    def fake_call(agent, prompt, raw_path):
        seen_prompts.append(prompt)
        # claude reproduces t1; nobody reproduces t2
        text = REF if (agent == "claude" and "statement t1" in prompt) else "+  console.log('no');\n"
        raw_path.write_text(text)
        return text

    out = run_probe([t1, t2], reference=lambda t: refs[t["id"]], call=fake_call,
                    raw_dir=tmp_path / "raw", tasks_dir=tasks_dir, workers=2)

    assert len(seen_prompts) == 4
    m1 = json.loads((tasks_dir / "t1" / "memo.json").read_text())
    assert m1["claude"]["similarity"] == 1.0
    assert m1["codex"]["similarity"] < MEMORISED_THRESHOLD
    assert Path(m1["claude"]["raw"]).exists()
    assert out == {"t1": True, "t2": False}
    ledger = json.loads((tasks_dir / "_ledger.json").read_text())
    assert ledger["t1"]["memorised"] is True
    assert ledger["t2"]["memorised"] is False
    assert ledger["t1"]["status"] == "kept"  # other fields untouched


def test_run_probe_call_failure_is_recorded_not_fatal(tmp_path):
    tasks_dir = tmp_path / "tasks"
    t1 = _task(tasks_dir, "t1")

    def failing(agent, prompt, raw_path):
        raise RuntimeError("usage limit")

    out = run_probe([t1], reference=lambda t: REF, call=failing,
                    raw_dir=tmp_path / "raw", tasks_dir=tasks_dir, workers=1)
    m1 = json.loads((tasks_dir / "t1" / "memo.json").read_text())
    assert m1["claude"]["similarity"] is None
    assert "usage limit" in m1["claude"]["error"]
    assert out == {"t1": None}  # undecided: must be re-run, never silently kept


def test_mark_memorised_list_ledger(tmp_path):
    p = tmp_path / "_ledger.json"
    p.write_text(json.dumps([{"id": "t1"}, {"id": "t2"}]))
    mark_memorised(p, {"t1": True})
    assert json.loads(p.read_text()) == [{"id": "t1", "memorised": True}, {"id": "t2"}]


def test_mark_memorised_missing_ledger_creates_it(tmp_path):
    p = tmp_path / "_ledger.json"
    mark_memorised(p, {"t1": False})
    assert json.loads(p.read_text()) == {"t1": {"memorised": False}}


def test_probe_runs_in_repo_free_container(tmp_path):
    from aa import memo_probe
    a = memo_probe.probe_docker_argv("claude", tmp_path / "out")
    s = " ".join(a)
    assert a[:4] == ["docker", "run", "--rm", "-i"] and memo_probe.PROBE_IMAGE in a
    assert "/work/actual" not in s and "actual-base" not in s
    mounts = [a[i + 1] for i, x in enumerate(a) if x == "-v"]
    assert mounts == [f"{tmp_path / 'out'}:/out"]
    assert "CLAUDE_CODE_OAUTH_TOKEN" in a and "CLAUDE_CONFIG_DIR=/tmp/cc" in a
    assert "cd /tmp/empty" in a[-1] and "--output-format json" in a[-1]
    c = memo_probe.probe_docker_argv("codex", tmp_path / "out", tmp_path / "auth")
    assert [c[i + 1] for i, x in enumerate(c) if x == "-v"] == [
        f"{tmp_path / 'out'}:/out", f"{tmp_path / 'auth'}:/codex-auth:ro"]
    assert "--skip-git-repo-check" in c[-1] and "cd /tmp/empty" in c[-1]
