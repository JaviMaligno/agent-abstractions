"""Chain runner (plan Task 3) with a fake agent.

The real container script runs locally under bash: a fresh copy of a small "image"
git repo stands in for each fresh container, and a fake agent (Python) acts on
``DO`` lines in its step statement. No Docker, no real agents.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from aa import chain_runner as cr
from aa import runner
from aa.chains import ChainError, list_zones, load_chain

FAKE_AGENT = r'''
import json, os, shutil, subprocess, sys
out, prompt = sys.argv[1], sys.argv[2]
cmds = [l[3:].strip() for l in open(prompt).read().splitlines() if l.startswith("DO ")]
def result(turns=3):
    with open(os.path.join(out, "transcript.jsonl"), "w") as f:
        f.write(json.dumps({"type": "result", "subtype": "success", "is_error": False,
                            "num_turns": turns, "result": "done",
                            "usage": {"input_tokens": 10, "output_tokens": 5}}) + "\n")
for c in cmds:
    op, *rest = c.split(" ", 2)
    if op == "APPEND":          # APPEND <path> <text>
        os.makedirs(os.path.dirname(rest[0]) or ".", exist_ok=True)
        with open(rest[0], "a") as f:
            f.write(rest[1] + "\n")
    elif op == "DELETE":
        os.remove(rest[0])
    elif op == "COMMIT":
        subprocess.run(["git", "-c", "commit.gpgsign=false", "commit", "-qam", "agent"], check=True)
    elif op == "RMGIT":
        shutil.rmtree(".git")
    elif op == "AMEND":         # rewrite the start commit itself (same message)
        subprocess.run(["git", "-c", "commit.gpgsign=false", "commit", "-q", "-a", "--amend",
                        "-m", "start"], check=True)
    elif op == "REINIT":        # a fresh repository whose root is a new "start"
        shutil.rmtree(".git")
        subprocess.run(["git", "init", "-q", "-b", "main"], check=True)
        subprocess.run(["git", "add", "-A"], check=True)
        subprocess.run(["git", "-c", "commit.gpgsign=false", "commit", "-qm", "start"], check=True)
    elif op == "ORPHAN":        # HEAD on an unrelated history; the old start still exists
        subprocess.run(["git", "checkout", "-q", "--orphan", "other"], check=True)
        subprocess.run(["git", "-c", "commit.gpgsign=false", "commit", "-qam", "other"], check=True)
    elif op == "INFRA_ONCE":     # first attempt: crash before doing anything
        marker = rest[0]
        if not os.path.exists(marker):
            open(marker, "w").close()
            sys.exit(1)
result()
'''


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "commit.gpgsign=false", *args], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_AUTHOR_NAME", "t")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "t@t")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "t")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "t@t")
    monkeypatch.setattr(runner, "image_digest", lambda tag: "sha256:test")
    # "image": variant history (must never reach the agent) + an uncommitted
    # install-step edit + an ignored node_modules dir.
    image = tmp_path / "image"
    (image / "src").mkdir(parents=True)
    (image / "src" / "a.ts").write_text("export const a = 1;\n")
    (image / "src" / "b.ts").write_text("export const b = 2;\n")
    (image / ".gitignore").write_text("node_modules\n")
    _git(image, "init", "-q", "-b", "main")
    _git(image, "add", "-A")
    _git(image, "commit", "-qm", "variant: SECRET treatment commit")
    (image / "package.json").write_text('{"installed": true}\n')
    (image / "node_modules" / "x").mkdir(parents=True)
    (image / "node_modules" / "x" / "i.js").write_text("1\n")
    fake = tmp_path / "fake_agent.py"
    fake.write_text(FAKE_AGENT)
    ctrs = tmp_path / "containers"
    ctrs.mkdir()
    seen: list[dict] = []

    def launcher(agent, cond, name, prompt_file, out_dir, tmp, wall):
        ctr = ctrs / f"{name}-{len(seen)}"
        shutil.copytree(image, ctr, symlinks=True)  # fresh container from the image
        seen.append({"name": name, "ctr": ctr})
        cmd = f"cd '{ctr}' && '{sys.executable}' '{fake}' '{out_dir}' '{prompt_file}'"
        script = cr.chain_container_script(agent, wall, workdir=str(ctr), out=str(out_dir),
                                           agent_cmd=cmd, auth="true")
        return ["bash", "-c", script], dict(os.environ)

    def executor(argv, env_, stdin_file, timeout_s, name):
        with stdin_file.open("rb") as fin:
            p = subprocess.run(argv, env=env_, stdin=fin, capture_output=True, timeout=120)
        return p.returncode, p.stderr.decode()[-4000:]

    return {"root": tmp_path, "image": image, "launcher": launcher, "executor": executor,
            "seen": seen, "tasks": tmp_path / "tasks2", "runs": tmp_path / "runs2"}


def make_chain(tasks: Path, zone: str, statements: list[str]) -> None:
    z = tasks / zone
    z.mkdir(parents=True, exist_ok=True)
    steps = []
    for i, s in enumerate(statements, start=1):
        (z / f"T{i}").mkdir(exist_ok=True)
        (z / f"T{i}" / "statement.md").write_text(s + "\n")
        (z / f"T{i}" / "hidden").mkdir(exist_ok=True)
        (z / f"T{i}" / "hidden" / "t.test.ts").write_text("HIDDEN TEST\n")
        steps.append({"id": f"T{i}", "kind": "rule", "consumers": ["c1"]})
    (z / "chain.json").write_text(json.dumps({"zone": zone, "steps": steps}))


def run(env, agent="claude", cond="R", zone="Z1", chain=0, **kw):
    return cr.run_chain(agent, cond, zone, chain, runs_root=env["runs"], tasks_root=env["tasks"],
                        wall_limit_s=60, launcher=env["launcher"], executor=env["executor"], **kw)


def agent_json(d: Path) -> dict:
    return json.loads((d / "agent.json").read_text())


def tree_of(ctr: Path) -> dict[str, str]:
    return {str(p.relative_to(ctr)): p.read_text() for p in sorted(ctr.rglob("*"))
            if p.is_file() and ".git" not in p.parts and "node_modules" not in p.parts}


# --------------------------------------------------------------------------- loader

def test_load_chain_and_validation(tmp_path):
    make_chain(tmp_path, "Z1", ["s1", "s2"])
    ch = load_chain("Z1", tmp_path)
    assert ch.step_ids == ("T1", "T2") and ch.steps[0].consumers == ("c1",)
    assert list_zones(tmp_path) == ["Z1"]
    meta = json.loads((tmp_path / "Z1" / "chain.json").read_text())
    meta["steps"][1]["id"] = "T3"
    (tmp_path / "Z1" / "chain.json").write_text(json.dumps(meta))
    with pytest.raises(ChainError):
        load_chain("Z1", tmp_path)
    with pytest.raises(ChainError):
        load_chain("Z9", tmp_path)


# --------------------------------------------------------------------------- carrying

def test_state_carried_between_steps(env):
    make_chain(env["tasks"], "Z1", [
        "DO APPEND src/a.ts // T1",
        "DO APPEND src/new.ts // T2 new consumer",
        "DO DELETE src/b.ts",
        "DO APPEND src/a.ts // T4",
    ])
    res = run(env)
    assert res.status == "ok"
    cdir = cr.chain_dir("claude", "R", "Z1", 0, env["runs"])
    recs = [agent_json(cdir / f"T{i}") for i in range(1, 5)]
    assert [r["status"] for r in recs] == ["ok"] * 4
    # Tree ids chain exactly: start of k == post of k-1.
    for prev, cur in zip(recs, recs[1:]):
        assert cur["carry"]["start_tree"] == prev["post_tree"]
        assert cur["carry"]["exact"] is True
    assert recs[0]["carry"] == {"from": "image", "patches": [], "expected_start_tree": None,
                                "start_tree": recs[0]["carry"]["start_tree"], "exact": None}
    assert recs[3]["carry"]["patches"] == ["T1/diff.patch", "T2/diff.patch", "T3/diff.patch"]
    # The container of T4 started with T1..T3's work.
    t4 = env["seen"][3]["ctr"]
    tree = tree_of(t4)
    assert tree["src/a.ts"] == "export const a = 1;\n// T1\n// T4\n"
    assert "src/new.ts" in tree and "src/b.ts" not in tree
    # Each step's diff holds only that step's change.
    d4 = (cdir / "T4" / "diff.patch").read_text()
    assert "+// T4" in d4 and "new.ts" not in d4
    chain = json.loads((cdir / "chain.json").read_text())
    assert chain["status"] == "ok" and set(chain["steps"].values()) == {"ok"}


def test_no_history_hidden_tests_or_bundle_reach_the_agent(env):
    make_chain(env["tasks"], "Z1", ["DO APPEND src/a.ts // T1", "DO APPEND src/a.ts // T2"])
    assert run(env).status == "ok"
    t2 = env["seen"][1]["ctr"]
    log = _git(t2, "log", "--format=%s", "--all")
    assert "SECRET" not in log and "agent" not in log.split()  # only the fresh start commit
    assert log.split() == ["start"]
    assert not any("HIDDEN" in v for v in tree_of(t2).values())
    assert not any(p.suffix in (".patch", ".tar") for p in t2.rglob("*")
                   if "node_modules" not in p.parts)


def test_agent_commit_is_kept_in_diff(env):
    make_chain(env["tasks"], "Z1", ["DO APPEND src/a.ts // T1\nDO COMMIT x",
                                    "DO APPEND src/b.ts // T2"])
    assert run(env).status == "ok"
    cdir = cr.chain_dir("claude", "R", "Z1", 0, env["runs"])
    assert "+// T1" in (cdir / "T1" / "diff.patch").read_text()
    assert tree_of(env["seen"][1]["ctr"])["src/a.ts"] == "export const a = 1;\n// T1\n"
    assert agent_json(cdir / "T2")["carry"]["exact"] is True


def _start_record(cdir: Path, step: str) -> dict:
    r = agent_json(cdir / step)
    return {k: r.get(k) for k in ("start_commit", "start_commit_after",
                                  "start_commit_ancestor", "start_commit_rewritten")}


def test_start_commit_recorded_before_and_after_the_agent(env):
    # Agent commits on top of `start` (allowed): the start commit is unchanged.
    make_chain(env["tasks"], "Z1", ["DO APPEND src/a.ts // T1\nDO COMMIT x",
                                    "DO APPEND src/b.ts // T2"])
    assert run(env).status == "ok"
    cdir = cr.chain_dir("claude", "R", "Z1", 0, env["runs"])
    for step in ("T1", "T2"):
        rec = _start_record(cdir, step)
        assert len(rec["start_commit"]) == 40
        assert rec == {"start_commit": rec["start_commit"],
                       "start_commit_after": rec["start_commit"],
                       "start_commit_ancestor": True, "start_commit_rewritten": False}


@pytest.mark.parametrize("op", ["AMEND", "REINIT", "ORPHAN", "RMGIT"])
def test_start_commit_rewritten_is_flagged(env, op):
    make_chain(env["tasks"], "Z1", [f"DO APPEND src/a.ts // T1\nDO {op} x"])
    assert run(env).status == "ok"
    cdir = cr.chain_dir("claude", "R", "Z1", 0, env["runs"])
    rec = _start_record(cdir, "T1")
    assert len(rec["start_commit"]) == 40
    assert rec["start_commit_rewritten"] is True
    if op in ("AMEND", "REINIT"):
        assert rec["start_commit_after"] not in (None, rec["start_commit"])
    if op == "RMGIT":
        assert rec["start_commit_after"] is None and rec["start_commit_ancestor"] is None
    if op == "ORPHAN":
        assert rec["start_commit_ancestor"] is False
    from aa import static3
    assert static3.runner_flags(agent_json(cdir / "T1")) == {"start_commit_rewritten": ["start"]}


def test_tree_fallback_when_agent_destroys_git(env):
    make_chain(env["tasks"], "Z1", ["DO APPEND src/a.ts // T1\nDO RMGIT x",
                                    "DO APPEND src/b.ts // T2",
                                    "DO APPEND src/b.ts // T3"])
    assert run(env).status == "ok"
    cdir = cr.chain_dir("claude", "R", "Z1", 0, env["runs"])
    r1, r2, r3 = (agent_json(cdir / f"T{i}") for i in (1, 2, 3))
    assert r1["status"] == "ok" and not r1["diff_ok"] and r1["tree_fallback"]
    with tarfile.open(cdir / "T1" / "tree.tar") as t:
        names = t.getnames()
    assert not any("node_modules" in n or n.rstrip("/") == "./.git" or n.startswith("./.git/") for n in names)
    assert "./src/a.ts" in names
    assert r2["carry"]["from"] == "T1/tree.tar" and r2["carry"]["patches"] == []
    assert r3["carry"] == r3["carry"] | {"from": "T1/tree.tar", "patches": ["T2/diff.patch"],
                                         "exact": True}
    tree = tree_of(env["seen"][2]["ctr"])
    assert "// T1" in tree["src/a.ts"] and tree["src/b.ts"].endswith("// T2\n// T3\n")


def test_broken_step_does_not_stop_the_chain(env):
    make_chain(env["tasks"], "Z1", ["DO APPEND src/a.ts this is {{ not typescript",
                                    "DO APPEND src/b.ts // T2"])
    res = run(env)
    assert res.status == "ok"
    tree = tree_of(env["seen"][1]["ctr"])
    assert "not typescript" in tree["src/a.ts"]


def test_chains_are_isolated(env):
    make_chain(env["tasks"], "Z1", ["DO APPEND src/a.ts // CHAIN-X", "DO APPEND src/b.ts // s2"])
    assert run(env, chain=0).status == "ok"
    make_chain(env["tasks"], "Z1", ["DO APPEND src/a.ts // CHAIN-Y", "DO APPEND src/b.ts // s2"])
    assert run(env, chain=1).status == "ok"
    assert run(env, cond="F", chain=0).status == "ok"
    t2_chain1 = tree_of(env["seen"][3]["ctr"])
    assert "CHAIN-Y" in t2_chain1["src/a.ts"] and "CHAIN-X" not in t2_chain1["src/a.ts"]
    t2_f = tree_of(env["seen"][5]["ctr"])
    assert "CHAIN-Y" in t2_f["src/a.ts"] and "CHAIN-X" not in t2_f["src/a.ts"]
    dirs = {cr.chain_dir("claude", c, "Z1", i, env["runs"]) for c, i in (("R", 0), ("R", 1), ("F", 0))}
    assert len(dirs) == 3 and all((d / "T2" / "agent.json").exists() for d in dirs)
    names = [e["name"] for e in env["seen"]]
    assert names[0] == "aa2-claude-r-z1-0-t1" and names[2] == "aa2-claude-r-z1-1-t1"


def test_infra_stops_chain_and_resume_continues(env):
    marker = env["root"] / "infra-marker"
    make_chain(env["tasks"], "Z1", ["DO APPEND src/a.ts // T1",
                                    f"DO INFRA_ONCE {marker}\nDO APPEND src/b.ts // T2",
                                    "DO APPEND src/a.ts // T3"])
    res = run(env)
    assert res.status == "infra" and res.step_path.name == "T2"
    cdir = cr.chain_dir("claude", "R", "Z1", 0, env["runs"])
    assert not (cdir / "T3").exists()
    t1_before = (cdir / "T1" / "agent.json").read_text()
    res = run(env)
    assert res.status == "ok"
    assert (cdir / "T1" / "agent.json").read_text() == t1_before  # not re-run
    assert len(env["seen"]) == 4  # T1, T2 (infra), T2, T3


def test_rerunning_a_step_drops_later_steps(env):
    make_chain(env["tasks"], "Z1", ["DO APPEND src/a.ts // T1", "DO APPEND src/b.ts // T2",
                                    "DO APPEND src/a.ts // T3"])
    assert run(env).status == "ok"
    cdir = cr.chain_dir("claude", "R", "Z1", 0, env["runs"])
    res = run(env, only_step="T2")
    assert res.status == "ok" and res.step_path.name == "T2"
    assert not (cdir / "T3").exists()
    assert run(env).status == "ok" and (cdir / "T3" / "agent.json").exists()


def test_only_step_requires_carried_predecessors(env):
    make_chain(env["tasks"], "Z1", ["DO APPEND src/a.ts // T1", "DO APPEND src/b.ts // T2"])
    res = run(env, only_step="T2")
    assert res.status != "ok" and res.step_path.name == "T1"
    assert env["seen"] == []


def test_carry_mismatch_is_setup_error(env, monkeypatch):
    make_chain(env["tasks"], "Z1", ["DO APPEND src/a.ts // T1", "DO APPEND src/b.ts // T2"])
    assert run(env, only_step="T1").status == "ok"
    cdir = cr.chain_dir("claude", "R", "Z1", 0, env["runs"])
    (cdir / "T1" / "post_tree").write_text("0" * 40 + "\n")
    res = run(env)
    assert res.status == "setup_error"
    rec = agent_json(cdir / "T2")
    assert rec["carry"]["exact"] is False and "carry mismatch" in rec["error"]
    assert json.loads((cdir / "chain.json").read_text())["status"] == "setup_error"
    assert run(env).status == "setup_error"  # final: not re-run
    assert len(env["seen"]) == 2


def test_missing_statement_is_harness_error_record(env):
    make_chain(env["tasks"], "Z1", ["DO APPEND src/a.ts // T1"])
    (env["tasks"] / "Z1" / "T1" / "statement.md").unlink()
    with pytest.raises(ChainError):
        run(env)


# --------------------------------------------------------------------------- container / argv

def test_docker_argv_isolation(tmp_path):
    argv = cr.chain_docker_argv("codex", "F", "aa2-codex-f-z1-0-t1", tmp_path / "p.txt",
                                tmp_path / "out", tmp_path / "auth", 1500)
    assert argv[:4] == ["docker", "run", "--rm", "-i"]
    assert "aa-actual:F" in argv
    mounts = [argv[i + 1] for i, a in enumerate(argv) if a == "-v"]
    assert mounts == [f"{tmp_path / 'p.txt'}:/task/prompt.txt:ro", f"{tmp_path / 'out'}:/out",
                      f"{tmp_path / 'auth'}:/codex-auth:ro"]
    assert "github.com:0.0.0.0" in argv
    script = argv[-1]
    assert "timeout 1500" in script and "model_reasoning_effort=medium" in script
    assert "--disable apps" in script and "hidden" not in script
    claude = cr.chain_docker_argv("claude", "R", "n", tmp_path / "p", tmp_path / "o")
    assert "CLAUDE_CODE_OAUTH_TOKEN" in claude and "--disallowedTools WebSearch,WebFetch" in claude[-1]
    with pytest.raises(ValueError):
        cr.chain_docker_argv("codex", "R", "n", tmp_path / "p", tmp_path / "o")


# --------------------------------------------------------------------------- scheduler

def test_build_chain_queue_and_indices():
    q = cr.build_chain_queue("claude", ["R", "F"], ["Z1", "Z2"], [0, 1])
    assert len(q) == 8 and len(set(q)) == 8
    assert {(j.zone, j.chain_idx) for j in q[:2]} == {("Z1", 0)}
    assert q == cr.build_chain_queue("claude", ["R", "F"], ["Z1", "Z2"], [0, 1])
    assert cr.parse_indices("3") == [0, 1, 2]
    assert cr.parse_indices("0,2-4") == [0, 2, 3, 4]


def test_scheduler_infra_backoff_and_exhaustion(tmp_path):
    jobs = cr.build_chain_queue("claude", ["R", "F"], ["Z1"], [0])
    step = tmp_path / "T2"
    step.mkdir()
    (step / "agent.json").write_text(json.dumps({"status": "infra"}))
    calls: dict[cr.ChainJob, int] = {}
    sleeps: list[float] = []

    def run_(j):
        calls[j] = calls.get(j, 0) + 1
        if j.cond == "R":
            return cr.ChainResult("infra", step)
        return cr.ChainResult("infra", step) if calls[j] == 1 else cr.ChainResult("ok", None)

    res = cr.ChainScheduler(jobs, run=run_, status_of=lambda j: None, workers=1,
                            sleep=sleeps.append, max_infra_attempts=3, log=lambda m: None).execute()
    r = next(j for j in jobs if j.cond == "R")
    f = next(j for j in jobs if j.cond == "F")
    assert res[r] == "infra_exhausted" and calls[r] == 3
    assert res[f] == "ok" and calls[f] == 2
    assert json.loads((step / "agent.json").read_text())["status"] == "infra_exhausted"
    assert sleeps  # global pause applied


def test_scheduler_skips_finished_chains_and_survives_exceptions():
    jobs = cr.build_chain_queue("codex", ["R", "F"], ["Z1"], [0])
    ran: list = []

    def run_(j):
        ran.append(j)
        raise RuntimeError("boom")

    res = cr.ChainScheduler(jobs, run=run_, workers=2, log=lambda m: None,
                            status_of=lambda j: "ok" if j.cond == "R" else None).execute()
    assert [j.cond for j in ran] == ["F"]
    assert {j.cond: s for j, s in res.items()} == {"R": "ok", "F": "harness_error"}


# --------------------------------------------------------------------------- CLI

def test_cli_chain_run_validates_and_dispatches(tmp_path, monkeypatch, capsys):
    from aa import cli
    assert cli.main(["chain", "run", "--agent", "claude", "--tasks", str(tmp_path)]) == 2
    make_chain(tmp_path, "Z2", ["s"])
    assert cli.main(["chain", "run", "--agent", "claude", "--conds", "A",
                     "--tasks", str(tmp_path)]) == 2
    seen = {}

    def fake_all(agent, conds, zones, chains, workers, runs_root, tasks_root):
        seen.update(agent=agent, conds=conds, zones=zones, chains=chains, workers=workers)
        return {}

    monkeypatch.setattr(cr, "run_all_chains", fake_all)
    assert cli.main(["chain", "run", "--agent", "codex", "--chains", "0,2", "--workers", "2",
                     "--tasks", str(tmp_path), "--runs", str(tmp_path / "r")]) == 0
    assert seen == {"agent": "codex", "conds": ["R", "F"], "zones": ["Z2"], "chains": [0, 2],
                    "workers": 2}
