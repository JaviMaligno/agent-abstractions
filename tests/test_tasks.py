import json
import subprocess
from pathlib import Path

import pytest

import aa.tasks as tasks
from aa.tasks import Candidate, DropReason, filter_reason


def c(**kw):
    base = dict(sha="abc1234", date="2026-03-01", subject="fix: x", files=["packages/loot-core/src/server/budget/a.ts"],
                test_files=["packages/loot-core/src/server/budget/a.test.ts"], ai_label=False, protected_hits=2)
    base.update(kw)
    return Candidate(**base)


# --- Step 1: filter_reason (plan tests) -------------------------------------

def test_ai_label_dropped():
    assert filter_reason(c(ai_label=True)) == "ai_label"


def test_deps_dropped():
    assert filter_reason(c(files=["package.json", "packages/loot-core/src/x.ts"])) == "touches_deps"
    assert filter_reason(c(files=["packages/loot-core/migrations/1700_x.sql"])) == "touches_deps"


def test_needs_tests_and_protected_sites():
    assert filter_reason(c(test_files=[])) == "no_tests"
    assert filter_reason(c(protected_hits=0)) == "no_protected_sites"


def test_ok():
    assert filter_reason(c()) is None


# --- extra filter cases -------------------------------------------------------

def test_deps_variants():
    assert filter_reason(c(files=["yarn.lock"])) == "touches_deps"
    assert filter_reason(c(files=["packages/loot-core/package.json"])) == "touches_deps"
    assert filter_reason(c(files=["packages/loot-core/migrations/1722_x.js"])) == "touches_deps"
    assert filter_reason(c(files=[".yarnrc.yml"])) == "touches_deps"
    # "migration" inside a source file name is not a migration directory.
    assert filter_reason(c(files=["packages/loot-core/src/server/migrate/migrations-helper.ts"])) is None


def test_filter_order_ai_label_wins():
    assert filter_reason(c(ai_label=True, files=["package.json"], test_files=[], protected_hits=0)) == "ai_label"
    assert filter_reason(c(files=["yarn.lock"], test_files=[], protected_hits=0)) == "touches_deps"


def test_is_test_file():
    assert tasks.is_test_file("packages/loot-core/src/server/a.test.ts")
    assert tasks.is_test_file("packages/loot-core/src/server/a.test.tsx")
    assert tasks.is_test_file("packages/loot-core/src/server/__tests__/helpers.ts")
    assert not tasks.is_test_file("packages/loot-core/src/server/a.ts")
    assert not tasks.is_test_file("packages/loot-core/src/server/testing.ts")


# --- protected_hits / patch parsing -------------------------------------------

PATCH = """\
diff --git a/packages/loot-core/src/server/a.ts b/packages/loot-core/src/server/a.ts
index 1111111..2222222 100644
--- a/packages/loot-core/src/server/a.ts
+++ b/packages/loot-core/src/server/a.ts
@@ -10 +10,2 @@ export function f() {
-  await db.update('transactions', { id, amount });
+  await db.updateWithSchema('transactions', { id, amount: amountToInteger(x) });
+  const y = 1;
@@ -20 +21 @@
--- comment that looks like a header
diff --git a/packages/loot-core/src/server/b.ts b/packages/loot-core/src/server/b.ts
index 3333333..4444444 100644
--- a/packages/loot-core/src/server/b.ts
+++ b/packages/loot-core/src/server/b.ts
@@ -1 +1 @@
-  runQuery(`DELETE FROM payees WHERE id = ?`, [id]);
+  runQuery("UPDATE payees SET name = ?", [n]);
diff --git a/packages/loot-core/src/server/a.test.ts b/packages/loot-core/src/server/a.test.ts
index 5555555..6666666 100644
--- a/packages/loot-core/src/server/a.test.ts
+++ b/packages/loot-core/src/server/a.test.ts
@@ -1 +1 @@
+  await db.insert('transactions', { amount: integerToAmount(1) });
"""


def test_parse_patch_files_and_hits():
    files, hits = tasks.parse_patch(PATCH)
    assert files == ["packages/loot-core/src/server/a.ts", "packages/loot-core/src/server/b.ts",
                     "packages/loot-core/src/server/a.test.ts"]
    # a.ts: 2 changed lines match (removed db.update, added updateWithSchema+amountToInteger);
    # b.ts: backtick DELETE matches, double-quoted UPDATE does not (Task 2 regex); test file ignored.
    assert hits == 3


def test_parse_patch_rename_lists_both_paths():
    p = ("diff --git a/packages/loot-core/package.json b/packages/loot-core/pkg.json\n"
         "similarity index 100%\nrename from packages/loot-core/package.json\n"
         "rename to packages/loot-core/pkg.json\n")
    files, hits = tasks.parse_patch(p)
    assert files == ["packages/loot-core/package.json", "packages/loot-core/pkg.json"]
    assert hits == 0


# --- git fixtures ---------------------------------------------------------------

def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def _commit(repo: Path, msg: str, date: str, files: dict[str, str | None]) -> str:
    for rel, content in files.items():
        p = repo / rel
        if content is None:
            p.unlink()
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    _git(repo, "add", "-A")
    env_date = f"{date}T12:00:00"
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", msg],
                   cwd=repo, check=True, capture_output=True,
                   env={"GIT_AUTHOR_DATE": env_date, "GIT_COMMITTER_DATE": env_date,
                        "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin", "HOME": str(repo)})
    return _git(repo, "rev-parse", "HEAD").strip()


SRC = "packages/loot-core/src/server/budget"


@pytest.fixture
def history(tmp_path):
    repo = tmp_path / "actual-base"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    shas = {}
    shas["old"] = _commit(repo, "init", "2024-06-01", {
        f"{SRC}/a.ts": "export const a = 1;\n",
        "package.json": "{}\n",
        "README.md": "x\n",
    })
    shas["fix"] = _commit(repo, "fix: budget rollover", "2025-05-02", {
        f"{SRC}/a.ts": "export const a = 1;\nawait db.update('zero_budgets', { amount });\n",
        f"{SRC}/a.test.ts": "test('a', () => {});\n",
    })
    shas["ai"] = _commit(repo, "feat: thing", "2026-02-01", {
        f"{SRC}/b.ts": "x = amountToInteger(y);\n",
        f"{SRC}/b.test.ts": "test('b', () => {});\n",
    })
    # body carries the [AI] label
    _git(repo, "commit", "--amend", "-qm", "feat: thing\n\nGenerated [AI] change")
    shas["ai"] = _git(repo, "rev-parse", "HEAD").strip()
    shas["deps"] = _commit(repo, "chore: bump", "2026-03-01", {
        f"{SRC}/c.ts": "await db.insert('x', {});\n",
        "package.json": "{\"a\": 1}\n",
    })
    shas["docs"] = _commit(repo, "docs only", "2026-04-01", {"README.md": "y\n"})
    shas["fix26"] = _commit(repo, "fix: payee merge", "2026-01-10", {
        f"{SRC}/a.ts": "export const a = 2;\nawait db.update('zero_budgets', { amount });\n",
        f"{SRC}/a.test.ts": "test('a', () => {});\ntest('a2', () => {});\n",
    })
    return repo, shas


def test_list_candidates_fields_and_order(history):
    repo, shas = history
    cands = tasks.list_candidates(repo, since="2024-10-01")
    by = {x.sha: x for x in cands}
    # docs-only commit doesn't touch loot-core/src; "old" predates since.
    assert set(by) == {shas["fix"], shas["ai"], shas["deps"], shas["fix26"]}
    assert by[shas["ai"]].ai_label is True
    assert by[shas["fix"]].ai_label is False
    assert "package.json" in by[shas["deps"]].files  # full diff, not only the pathspec
    assert by[shas["fix"]].test_files == [f"{SRC}/a.test.ts"]
    assert by[shas["fix"]].protected_hits == 1
    assert by[shas["fix"]].date == "2025-05-02"
    # 2026 first (newest first), then older years
    assert [x.sha for x in cands] == [shas["deps"], shas["ai"], shas["fix26"], shas["fix"]]


def test_mine_requires_frozen_tag(history, tmp_path, monkeypatch):
    repo, shas = history
    root = tmp_path / "harness"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _commit(root, "x", "2026-10-05", {"f": "1\n"})
    monkeypatch.setattr(tasks, "ROOT", root)
    with pytest.raises(RuntimeError, match="aplus-frozen"):
        tasks.mine(base=repo)
    _git(root, "tag", "aplus-frozen")
    assert len(tasks.mine(base=repo)) == 4


def test_preview_counts_reasons_without_tag(history, tmp_path, monkeypatch):
    repo, shas = history
    out = tmp_path / "tasks"
    monkeypatch.setattr(tasks, "TASKS", out)
    counts = tasks.preview(base=repo)
    # fix26 only edits a non-protected line of a.ts (-U0) -> no_protected_sites
    assert counts == {"ai_label": 1, "touches_deps": 1, "no_protected_sites": 1, "ok": 1}
    assert not out.exists()


# --- Step 3: materialise --------------------------------------------------------

@pytest.fixture
def mat_env(history, tmp_path, monkeypatch):
    """Base clone at the newest commit + two variant trees (fresh single-commit repos)."""
    repo, shas = history
    root = tmp_path / "harness"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _commit(root, "x", "2026-10-05", {"f": "1\n"})
    _git(root, "tag", "aplus-frozen")
    monkeypatch.setattr(tasks, "ROOT", root)
    variants = tmp_path / "variants"
    from aa.substrate import fresh_repo
    fresh_repo(repo, variants / "A")
    vp = fresh_repo(repo, variants / "AP")
    return repo, shas, variants, vp


def test_materialise_writes_task_dir(mat_env, tmp_path):
    repo, shas, variants, _ = mat_env
    out = tmp_path / "tasks"
    cand = next(x for x in tasks.list_candidates(repo) if x.sha == shas["fix26"])
    res = tasks.materialise(cand, base=repo, variants=variants, out=out, conds=("A", "AP"))
    assert isinstance(res, Path)
    meta = json.loads((res / "task.json").read_text())
    assert meta["sha"] == shas["fix26"]
    assert meta["hidden_tests"] == [f"{SRC}/a.test.ts"]
    assert meta["touched_files"] == [f"{SRC}/a.ts"]
    assert meta["per_condition"] == {"A": {"revert_patch": "revert.A.patch"},
                                     "AP": {"revert_patch": "revert.AP.patch"}}
    assert meta["selected"] is False
    patch = (res / "revert.A.patch").read_text()
    assert "-export const a = 2;" in patch and "+export const a = 1;" in patch
    assert "-test('a2'" in patch  # test files reverted in the start tree too
    # variant trees are untouched
    assert (variants / "A" / SRC / "a.ts").read_text().startswith("export const a = 2;")
    loaded = tasks.load_tasks(selected_only=False, root=out)
    assert [t.sha for t in loaded] == [shas["fix26"]]
    assert tasks.load_tasks(selected_only=True, root=out) == []


def test_materialise_revert_conflict_drops(mat_env, tmp_path):
    repo, shas, variants, vp = mat_env
    # AP rewrites the reverted line differently -> 3-way conflict on AP only.
    (vp / SRC / "a.ts").write_text("export const a = 2;\nawait domain.budget.set({ amount });\n")
    _git(vp, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "variant")
    out = tmp_path / "tasks"
    cand = next(x for x in tasks.list_candidates(repo) if x.sha == shas["fix26"])
    res = tasks.materialise(cand, base=repo, variants=variants, out=out, conds=("A", "AP"))
    assert res == DropReason("revert_conflict:AP")
    assert not out.exists()


def test_materialise_superseded_drops(mat_env, tmp_path):
    repo, shas, variants, _ = mat_env
    out = tmp_path / "tasks"
    # A commit whose source change was undone later: the revert is a no-op on source files.
    _commit(repo, "prep", "2026-04-30", {f"{SRC}/d.ts": "export const d = 1;\n"})
    sup = _commit(repo, "fix: temp", "2026-05-01", {f"{SRC}/d.ts": "await db.update('t', {});\n",
                                                    f"{SRC}/d.test.ts": "test('d', () => {});\n"})
    _commit(repo, "undo temp src", "2026-05-02", {f"{SRC}/d.ts": "export const d = 1;\n"})
    from aa.substrate import fresh_repo
    fresh_repo(repo, variants / "A")
    cand = next(x for x in tasks.list_candidates(repo) if x.sha == sup)
    res = tasks.materialise(cand, base=repo, variants=variants, out=out, conds=("A",))
    assert res == DropReason("empty_revert:A")


def test_materialise_requires_frozen_tag(history, tmp_path, monkeypatch):
    repo, shas = history
    root = tmp_path / "harness"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    monkeypatch.setattr(tasks, "ROOT", root)
    with pytest.raises(RuntimeError, match="aplus-frozen"):
        tasks.materialise(c(), base=repo, variants=tmp_path, out=tmp_path / "t")


def test_non_utf8_content_round_trips(mat_env, tmp_path):
    repo, shas, variants, _ = mat_env
    (repo / SRC / "csv.ts").write_bytes(b"export const s = 'caf\xe9';\n")
    _commit(repo, "prep csv", "2026-06-01", {})
    (repo / SRC / "csv.ts").write_bytes(b"export const s = 'caf\xe9 2';\nawait db.update('t', {});\n")
    sha = _commit(repo, "fix: csv", "2026-06-02", {f"{SRC}/csv.test.ts": "test('c', () => {});\n"})
    from aa.substrate import fresh_repo
    fresh_repo(repo, variants / "A")
    cand = next(x for x in tasks.list_candidates(repo) if x.sha == sha)
    assert cand.protected_hits == 1
    res = tasks.materialise(cand, base=repo, variants=variants, out=tmp_path / "tasks", conds=("A",))
    assert isinstance(res, Path)
    assert b"+export const s = 'caf\xe9';" in (res / "revert.A.patch").read_bytes()
