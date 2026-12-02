"""Cost-per-task study, hard arm (spec amendment 2026-12-02): four study-2 chain steps
run standalone in condition R from the reference tree."""
import io
import json
import tarfile
from collections import defaultdict
from dataclasses import asdict
from pathlib import Path

import pytest

from aa import chain_eval as ce
from aa import chain_runner as cr
from aa import config, cost_hard, cost_run, runner
from aa import cost_summary as cs
from aa.agents import parse_claude_stream
from aa.chains import load_chain
from aa.cli import _cost_arm, build_parser, cost_summary_inputs

F = Path(__file__).parent / "fixtures"
LOOT_C = "/work/actual/packages/loot-core"


@pytest.fixture(autouse=True)
def _no_docker(monkeypatch):
    monkeypatch.setattr(runner, "image_cli_versions", lambda tag: {})
    monkeypatch.setattr(runner, "image_digest", lambda tag: None)


def _members(tar_path: Path) -> dict[str, bytes]:
    with tarfile.open(tar_path) as t:
        return {m.name: t.extractfile(m).read() for m in t.getmembers() if m.isfile()}


# --------------------------------------------------------------------------- steps

def test_steps_tier_limits_and_resolution():
    assert set(cost_hard.STEPS) == {"Z2-T3", "Z2-T4", "Z4-T1", "Z4-T3"}
    # zone-interleaved
    assert [s.split("-")[0] for s in cost_hard.STEPS[:2]] == ["Z2", "Z4"]
    assert cost_hard.COND == "R" and cost_hard.TIER == "hard"
    assert cost_hard.WALL_LIMIT_S == 1500
    assert cost_hard.RUNS.name == "runs-cost-hard" and cost_hard.OUT.name == "cost-hard"
    assert cost_hard.resolve_steps("all") == list(cost_hard.STEPS)
    assert cost_hard.resolve_steps("Z4-T3,Z2-T3") == ["Z2-T3", "Z4-T3"]
    with pytest.raises(ValueError):
        cost_hard.resolve_steps("Z1-T1")
    with pytest.raises(ValueError):
        cost_hard.split_step("issue-5012")


@pytest.mark.parametrize("step,prior", [
    ("Z2-T3", ["T1", "T2"]), ("Z2-T4", ["T1", "T2", "T3"]),
    ("Z4-T1", []), ("Z4-T3", ["T1", "T2"]),
])
def test_start_tree_is_the_zone_reference_chain_in_order(step, prior, tmp_path):
    zone = step.split("-")[0]
    pats = cost_hard.reference_patches(step)
    assert pats == [config.ROOT / "tasks2" / zone / t / "reference.R.patch" for t in prior]
    plan = cost_hard.write_start_bundle(step, tmp_path / "start.tar")
    m = _members(tmp_path / "start.tar")
    names = sorted(m)  # the container applies patches/* in name order
    assert names == [f"patches/{i:02d}-{t}.patch" for i, t in enumerate(prior, start=1)]
    assert [m[n] for n in names] == [p.read_bytes() for p in pats]
    assert plan["from"] == "image" and plan["patches"] == [
        f"{zone}/{t}/reference.R.patch" for t in prior]
    assert len(plan["sha256"]) == len(prior)


def test_missing_reference_patch_is_an_error(tmp_path):
    import shutil
    root = tmp_path / "tasks2"
    shutil.copytree(config.ROOT / "tasks2" / "Z2", root / "Z2")
    (root / "Z2" / "T2" / "reference.R.patch").write_text("")
    with pytest.raises(ValueError, match="T2"):
        cost_hard.reference_patches("Z2-T3", root)


# ------------------------------------------------- identity with the chain runner

def _prior_chain_dir(tmp_path: Path, step: str) -> tuple[Path, int, object]:
    """A runs2 chain dir whose earlier steps' verified diffs are the reference patches
    (what a chain with perfect earlier steps carries)."""
    zone, sid = cost_hard.split_step(step)
    chain = load_chain(zone)
    k = chain.step_ids.index(sid)
    cdir = cr.chain_dir("claude", "R", zone, 0, tmp_path / "runs2")
    for s in chain.steps[:k]:
        d = cdir / s.id
        d.mkdir(parents=True)
        (d / "agent.json").write_text(json.dumps({"status": "ok"}))
        (d / "diff.patch").write_bytes((chain.root / s.id / "reference.R.patch").read_bytes())
        (d / "diff_ok").write_text("")
        (d / "post_tree").write_text(f"tree-{s.id}")
    return cdir, k, chain


@pytest.mark.parametrize("step", cost_hard.STEPS)
def test_prompt_bundle_and_container_match_the_chain_runner(step, tmp_path):
    cdir, k, chain = _prior_chain_dir(tmp_path, step)
    seen: dict[str, dict] = defaultdict(dict)

    def launcher(who):
        def f(agent, cond, name, prompt_file, out, tmp, wall, turns):
            seen[who].update(prompt=prompt_file.read_text(), cond=cond, wall=wall,
                             turns=turns, agent=agent)
            argv = cr.chain_docker_argv(agent, cond, name, prompt_file, out, None, wall,
                                        turns)
            seen[who]["script"] = argv[-1]
            seen[who]["image"] = argv[-4]
            return argv, {}
        return f

    def executor(who):
        def f(argv, env, stdin_file, timeout, name):
            seen[who]["bundle"] = _members(stdin_file)
            return 0, ""
        return f

    cr.run_step("claude", "R", chain, 0, k, runs_root=tmp_path / "runs2",
                launcher=launcher("chain"), executor=executor("chain"))
    cost_hard.run_one("claude", step, 0, root=tmp_path / "runs-cost-hard",
                      wall_limit_s=config.WALL_LIMIT_S,
                      launcher=launcher("hard"), executor=executor("hard"))
    ch, hd = seen["chain"], seen["hard"]
    assert hd["prompt"] == ch["prompt"]
    assert hd["prompt"] == runner.render_prompt(chain.steps[k].statement())
    assert chain.steps[k].statement().strip() in hd["prompt"]
    # same patches, same order, same bytes (only the bundle member names differ by
    # the carried step's name, which is the same T<i>)
    assert list(hd["bundle"].values()) == list(ch["bundle"].values())
    assert sorted(hd["bundle"]) == sorted(ch["bundle"])
    # same container script and image (condition R)
    assert hd["script"] == ch["script"] and hd["image"] == ch["image"] == "aa-actual:R"
    assert hd["cond"] == "R" and hd["turns"] == config.TURN_LIMIT


def test_run_one_defaults_and_agent_json(tmp_path):
    root = tmp_path / "runs-cost-hard"
    got = {}

    def launcher(agent, cond, name, prompt_file, out, tmp, wall, turns):
        got.update(cond=cond, name=name, wall=wall, turns=turns, out=out)
        return ["docker"], {}

    def executor(argv, env, stdin_file, timeout, name):
        out = got["out"]
        got["timeout"] = timeout
        (out / "setup_ok").write_text("")
        (out / "exit_code").write_text("0")
        (out / "transcript.jsonl").write_text((F / "claude-stream-ok.jsonl").read_text())
        (out / "start_tree").write_text("abc123\n")
        (out / "post_tree").write_text("def456\n")
        (out / "diff.patch").write_text("")
        (out / "diff_ok").write_text("")
        return 0, ""

    rd = cost_hard.run_one("claude", "Z2-T3", 1, root=root, launcher=launcher,
                           executor=executor)
    assert rd == root / "Z2-T3" / "claude" / "1"
    assert got["cond"] == "R" and got["wall"] == 1500 and got["turns"] == 60
    assert got["timeout"] == 1500 + cr.HOST_GRACE_S
    assert got["name"].startswith("aa-cost-hard-") and got["name"].endswith("-claude-z2-t3-1")
    meta = json.loads((rd / "agent.json").read_text())
    assert meta["status"] == "ok" and meta["task"] == "Z2-T3" and meta["pass"] == 1
    assert (meta["tier"], meta["arm"], meta["cond"], meta["zone"], meta["step"]) == \
        ("hard", "hard", "R", "Z2", "T3")
    assert meta["start"]["patches"] == ["Z2/T1/reference.R.patch", "Z2/T2/reference.R.patch"]
    assert meta["start"]["start_tree"] == "abc123"
    assert meta["usage"]["output_tokens"] == 144 and meta["wall_limit_s"] == 1500
    assert json.loads((rd / "start.json").read_text())["bundle_names"] == [
        "01-T1.patch", "02-T2.patch"]
    assert cost_hard.start_tree_consistency(root) == {"Z2-T3": ["abc123"]}


def test_scheduler_is_the_cost_queue_in_condition_r(tmp_path):
    root = tmp_path / "r"
    calls = []

    def fake(job):
        calls.append(job)
        d = cost_hard.run_dir(job.task, job.agent, job.pass_idx, root)
        d.mkdir(parents=True)
        (d / "agent.json").write_text(json.dumps({"status": "ok"}))
        return d

    # one cell already final: skipped (resumable)
    done = cost_hard.run_dir("Z4-T1", "haiku", 0, root)
    done.mkdir(parents=True)
    (done / "agent.json").write_text(json.dumps({"status": "timeout"}))
    sched = cost_hard.make_scheduler(["haiku", "opus"], cost_hard.STEPS, 2, root=root,
                                     workers=1, run=fake, log=lambda s: None)
    res = sched.execute()
    assert len(res) == 16 and all(j.cond == "R" for j in sched.jobs)
    assert not any((j.task, j.agent, j.pass_idx) == ("Z4-T1", "haiku", 0) for j in calls)
    assert [j.pass_idx for j in calls] == sorted(j.pass_idx for j in calls)


# --------------------------------------------------------------------------- evaluate

def _report(chain, upto: int, fail: str | None = None) -> dict:
    """A vitest report over steps 1..upto's hidden files where every consumers.json test
    passes (``fail``: that test name fails)."""
    by_file: dict[str, list[dict]] = defaultdict(list)
    for s in chain.steps[:upto]:
        for h in s.hidden:
            by_file[h[len(config.LOOT) + 1:]]
        for name in s.tests:
            # a bare fullName matches in any of the step's hidden files
            f, full = name.split("::", 1) if "::" in name else (s.hidden[0], name)
            by_file[f[len(config.LOOT) + 1:]].append(
                {"fullName": full, "status": "failed" if name == fail else "passed"})
    for f, a in by_file.items():
        if not a:
            a.append({"fullName": "extra", "status": "passed"})
    return {"testResults": [{"name": f"{LOOT_C}/{f}", "status": "passed",
                             "assertionResults": a} for f, a in by_file.items()]}


def _hard_run(tmp_path: Path, step: str, status: str = "ok") -> Path:
    u, _ = parse_claude_stream((F / "claude-stream-ok.jsonl").read_text().splitlines())
    zone, sid = cost_hard.split_step(step)
    rd = tmp_path / "runs-cost-hard" / step / "claude" / "0"
    rd.mkdir(parents=True)
    (rd / "agent.json").write_text(json.dumps({
        "status": status, "agent": "claude", "task": step, "pass": 0, "cond": "R",
        "model": "claude-sonnet-5-5", "usage": asdict(u), "wall_s": 30.0, "arm": "hard",
        "tier": "hard", "zone": zone, "step": sid, "start": {"start_tree": "s1"}}))
    (rd / "diff.patch").write_text("diff --git a/x b/x\n")
    (rd / "diff_ok").write_text("")
    (rd / "start_tree").write_text("s1")
    (rd / "post_tree").write_text("p1")
    return rd


@pytest.mark.parametrize("step", cost_hard.STEPS)
def test_correctness_is_the_chain_evaluators_check(step, tmp_path):
    zone, sid = cost_hard.split_step(step)
    chain = ce.load_chain(zone)
    st = chain.step(sid)
    rd = _hard_run(tmp_path, step)
    seen = {}

    def execute(argv, timeout):
        seen["argv"] = argv
        out = rd / "eval"
        (out / "report.json").write_text(json.dumps(_report(chain, st.index)))
        (out / "start_tree").write_text("s1")
        (out / "post_tree").write_text("p1")
        (out / "eval_done").write_text("done")
        return 0

    r = cost_hard.evaluate_run(rd, execute=execute, checker_dir=tmp_path)
    argv, script = seen["argv"], seen["argv"][-1]
    assert r["correct"] is True and r["eval_error"] is None
    assert (r["task"], r["tier"], r["arm"], r["cond"]) == (step, "hard", "hard", "R")
    assert r["hidden"]["consumers_passed"] == r["hidden"]["consumers_total"] == len(st.consumers)
    assert r["tree_check"] == {"start": True, "post": True}
    assert r["cost_usd"] is not None and r["tokens"]["output"] == 144
    # no lint, typecheck or duplication; the reference chain, then the agent's diff
    assert "yarn lint" not in script and "tsgo" not in script and "jscpd" not in script
    applies = [f"/chain/run/eval/start/{i:02d}-{s.id}.patch"
               for i, s in enumerate(chain.steps[:st.index - 1], start=1)]
    pos = [script.index(a) for a in applies]
    assert pos == sorted(pos)
    assert script.index("/chain/run/diff.patch") > max(pos, default=-1)
    assert "aa-actual:R" in argv and "--network" in argv
    assert f"{rd}:/chain/run:ro" in argv and f"{rd / 'eval'}:/out" in argv
    for i, s in enumerate(chain.steps[:st.index - 1], start=1):
        assert (rd / "eval" / "start" / f"{i:02d}-{s.id}.patch").read_bytes() == \
            (chain.dir / s.id / "reference.R.patch").read_bytes()
    # the hidden tests of steps 1..k are staged, as in the chain evaluator
    for s in chain.steps[:st.index]:
        for h in s.hidden:
            assert (rd / "eval" / "hidden_src" / h).is_file() and h in script
    # the same verdict as the chain evaluator's own function on that report
    assert ce.step_outcome(_report(chain, st.index), st)["correct"] is True


def test_one_failing_consumer_test_is_incorrect(tmp_path):
    chain = ce.load_chain("Z2")
    st = chain.step("T3")
    rd = _hard_run(tmp_path, "Z2-T3")
    bad = next(iter(st.tests))

    def execute(argv, timeout):
        (rd / "eval" / "report.json").write_text(json.dumps(_report(chain, 3, fail=bad)))
        (rd / "eval" / "eval_done").write_text("done")
        return 0

    r = cost_hard.evaluate_run(rd, execute=execute, checker_dir=tmp_path)
    assert r["correct"] is False and r["hidden"]["failed"] == 1
    assert r["hidden"]["consumers_passed"] == len(st.consumers) - 1


def test_earlier_step_failures_do_not_change_correctness(tmp_path):
    chain = ce.load_chain("Z2")
    rd = _hard_run(tmp_path, "Z2-T3")
    bad = next(iter(chain.step("T1").tests))

    def execute(argv, timeout):
        (rd / "eval" / "report.json").write_text(json.dumps(_report(chain, 3, fail=bad)))
        (rd / "eval" / "eval_done").write_text("done")
        return 0

    r = cost_hard.evaluate_run(rd, execute=execute, checker_dir=tmp_path)
    assert r["correct"] is True
    assert r["hidden"]["carried_detail"]["T1"]["correct"] is False


def test_timeout_never_correct_and_eval_error_never_correct(tmp_path):
    chain = ce.load_chain("Z4")
    rd = _hard_run(tmp_path, "Z4-T1", status="timeout")

    def execute(argv, timeout):
        (rd / "eval" / "report.json").write_text(json.dumps(_report(chain, 1)))
        (rd / "eval" / "eval_done").write_text("done")
        return 0

    r = cost_hard.evaluate_run(rd, execute=execute, checker_dir=tmp_path)
    assert r["correct"] is False and r["hidden_pass_despite_timeout"] is True

    rd2 = _hard_run(tmp_path / "b", "Z4-T1")

    def broken(argv, timeout):
        (rd2 / "eval" / "eval_error").write_text("diff_apply")
        return 0

    r2 = cost_hard.evaluate_run(rd2, execute=broken, checker_dir=tmp_path)
    assert r2["correct"] is False and r2["eval_error"] == "diff_apply"


def test_evaluate_all_uses_the_hard_evaluator(tmp_path, monkeypatch):
    rd = _hard_run(tmp_path, "Z2-T4")
    seen = []
    monkeypatch.setattr(cost_hard, "evaluate_run", lambda d, **kw: seen.append(d) or None)
    cost_hard.evaluate_all(tmp_path / "runs-cost-hard", log=lambda s: None)
    assert seen == [rd]


# --------------------------------------------------------------------------- CLI

def test_cli_defaults_keep_phase1():
    p = build_parser()
    for cmd in ("run", "evaluate", "summary"):
        a = p.parse_args(["cost", cmd])
        assert a.arm == "phase1" and a.runs is None
    a = p.parse_args(["cost", "run"])
    assert a.wall_limit_s is None and _cost_arm(a.arm)["wall"] == 900
    assert _cost_arm("phase1")["runs"] == cost_run.RUNS
    assert _cost_arm("phase1")["evaluate_all"] is cost_run.evaluate_all
    assert _cost_arm("hard")["wall"] == 1500 and _cost_arm("hard")["runs"] == cost_hard.RUNS
    roots, out, _ = cost_summary_inputs(p.parse_args(["cost", "summary"]))
    assert roots == [cost_run.RUNS] and out == config.ROOT / "out" / "cost"
    roots, out, _ = cost_summary_inputs(p.parse_args(["cost", "summary", "--arm", "hard"]))
    assert roots == [cost_hard.RUNS] and out == config.ROOT / "out" / "cost-hard"
    roots, out, _ = cost_summary_inputs(p.parse_args(["cost", "summary", "--arm", "both"]))
    assert roots == [cost_run.RUNS, cost_hard.RUNS]
    assert out == config.ROOT / "out" / "cost-combined"
    with pytest.raises(SystemExit):
        p.parse_args(["cost", "run", "--arm", "both"])


def test_cli_dry_runs(capsys, tmp_path):
    from aa import cli
    p = build_parser()
    a = p.parse_args(["cost", "run", "--dry-run", "--agents", "haiku", "--tasks", "easy",
                      "--runs", str(tmp_path / "a")])
    assert cli._cmd_cost_run(a) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 5 and all(ln.split("\t")[1] == "easy" for ln in lines)
    a = p.parse_args(["cost", "run", "--arm", "hard", "--dry-run", "--reps", "3",
                      "--runs", str(tmp_path / "b")])
    assert cli._cmd_cost_run(a) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 72  # 4 steps x 6 agents x 3 reps
    assert {ln.split("\t")[2] for ln in lines} == set(cost_hard.STEPS)
    # the summaries' label, apart from phase 1's hard tier (result.json keeps "hard")
    assert {ln.split("\t")[1] for ln in lines} == {cs.HARD_ARM_TIER}
    a = p.parse_args(["cost", "run", "--arm", "hard", "--tasks", "hard", "--dry-run"])
    assert a.tasks == "hard"
    bad = p.parse_args(["cost", "run", "--arm", "hard", "--tasks", "easy", "--dry-run"])
    assert cli._cmd_cost_run(bad) == 2


def test_cli_hard_run_checks_the_r_image(monkeypatch, capsys):
    from aa import cli
    asked = []
    monkeypatch.setattr(runner, "image_cli_problem", lambda c: asked.append(c) or "stale")
    monkeypatch.setattr(cost_hard, "run_all", lambda *a, **k: pytest.fail("must not run"))
    args = build_parser().parse_args(["cost", "run", "--arm", "hard", "--agents", "haiku"])
    assert cli._cmd_cost_run(args) == 2 and asked == ["R"]


# --------------------------------------------------------------------------- summary

def _r(task, agent, rep, correct, cost, arm=None):
    r = {"task": task, "tier": "hard" if arm == "hard" else cost_run.TASK_TIER.get(task),
         "agent": agent, "model": config.MODELS[agent], "rep": rep, "status": "ok",
         "correct": correct, "cost_usd": cost, "usage": {}, "turns": 10, "tool_calls": 9,
         "wall_s": 100.0, "cli_cost_usd": None,
         "tokens": {"fresh_input": 1, "cache_write": 2, "cache_read": 3, "output": 4,
                    "reasoning_output": None}}
    if arm:
        r["arm"] = arm
    return r


def _rows():
    rows = []
    for s in ("Z2-T3", "Z4-T1"):
        rows += [_r(s, "haiku", i, i == 0, 0.10, "hard") for i in range(3)]
        rows += [_r(s, "opus", i, True, 0.20, "hard") for i in range(3)]
    rows += [_r("issue-5012", "haiku", i, True, 0.05) for i in range(2)]
    rows += [_r("issue-5012", "opus", i, True, 0.50) for i in range(2)]
    return rows


def test_hard_arm_summary_alone():
    s = cs.summarise([r for r in _rows() if r.get("arm") == "hard"], boot=50)
    h = s["cells"][cs.HARD_ARM_TIER]["haiku"]
    assert (h["n"], h["solved"]) == (6, 2) and h["cost_per_solved"] == pytest.approx(0.30)
    assert not s["cells"]["hard"] and not s["cells"]["all"]  # one tier: no repeated "all"
    c = s["pairs"]["haiku->opus"]["tiers"][cs.HARD_ARM_TIER]["compare"]
    assert c["tasks"] == 2  # bootstrap over the steps
    assert c["cps_ratio"] == pytest.approx(0.20 / 0.30)
    assert set(s["pairs"]["haiku->opus"]["tiers"]) == {cs.HARD_ARM_TIER}
    md = cs.render_markdown(s, cs.TITLES["hard"])
    assert md.startswith("# Cost per solved task: hard arm") and "## hard-arm" in md
    assert "chain steps in the hard-arm tier" in md


def test_combined_summary_keeps_tiers_apart(tmp_path):
    rows = _rows()
    for root, keep in ((tmp_path / "p1", lambda r: "arm" not in r),
                       (tmp_path / "hd", lambda r: r.get("arm") == "hard")):
        for r in filter(keep, rows):
            d = root / r["task"] / r["agent"] / str(r["rep"])
            d.mkdir(parents=True)
            (d / "result.json").write_text(json.dumps(r))
    j, m = cs.write_summary([tmp_path / "p1", tmp_path / "hd"], tmp_path / "out", boot=20,
                            title=cs.TITLES["both"])
    data = json.loads(j.read_text())
    assert data["cells"]["hard"]["haiku"]["n"] == 2  # phase-1 hard tier only
    assert data["cells"][cs.HARD_ARM_TIER]["haiku"]["n"] == 6
    assert data["cells"]["all"]["haiku"]["n"] == 8
    assert data["tiers"][cs.HARD_ARM_TIER] == list(cost_hard.STEPS)
    text = m.read_text()
    assert "## hard\n" in text and "## hard-arm\n" in text and "## all\n" in text


def test_phase1_summary_text_unchanged_by_the_hard_arm():
    rows = [r for r in _rows() if "arm" not in r]
    md = cs.render_markdown(cs.summarise(rows, boot=20))
    assert md.startswith("# Cost per solved task\n")
    assert "Intervals: bootstrap over tasks." in md and "hard-arm" not in md


# --------------------------------------------------------------------------- review fixes

def _fake_docker(start_tree: str | None):
    got = {}

    def launcher(agent, cond, name, prompt_file, out, tmp, wall, turns):
        got["out"] = out
        return ["docker"], {}

    def executor(argv, env, stdin_file, timeout, name):
        out = got["out"]
        (out / "setup_ok").write_text("")
        (out / "exit_code").write_text("0")
        (out / "transcript.jsonl").write_text((F / "claude-stream-ok.jsonl").read_text())
        if start_tree:
            (out / "start_tree").write_text(start_tree + "\n")
        (out / "post_tree").write_text("p\n")
        (out / "diff.patch").write_text("")
        (out / "diff_ok").write_text("")
        return 0, ""
    return {"launcher": launcher, "executor": executor}


def test_runs_of_a_step_must_start_from_the_pinned_tree(tmp_path):
    root = tmp_path / "runs-cost-hard"
    rd = cost_hard.run_one("claude", "Z2-T3", 0, root=root, **_fake_docker("t1"))
    meta = json.loads((rd / "agent.json").read_text())
    assert meta["status"] == "ok" and meta["error"] == ""
    assert meta["start"]["expected_start_tree"] == "t1" and meta["start"]["exact"] is True
    assert cost_hard.pinned_start_tree("Z2-T3", root) == "t1"
    # same tree: fine; another tree (image rebuilt between runs): setup_error
    rd = cost_hard.run_one("haiku", "Z2-T3", 0, root=root, **_fake_docker("t1"))
    assert json.loads((rd / "agent.json").read_text())["status"] == "ok"
    rd = cost_hard.run_one("opus", "Z2-T3", 0, root=root, **_fake_docker("t2"))
    meta = json.loads((rd / "agent.json").read_text())
    assert meta["status"] == "setup_error" and meta["start"]["exact"] is False
    assert meta["error"].startswith("start_tree_mismatch: start_tree t2 != pinned t1")
    assert cost_hard.pinned_start_tree("Z2-T3", root) == "t1"  # the pin never moves
    # another step pins its own tree; a run without a start tree pins nothing
    rd = cost_hard.run_one("opus", "Z4-T1", 0, root=root, **_fake_docker(None))
    assert json.loads((rd / "agent.json").read_text())["start"]["exact"] is None
    assert cost_hard.pinned_start_tree("Z4-T1", root) is None
    # the pin lives beside the run dirs, out of the layout's globs
    assert cost_hard.start_tree_consistency(root) == {"Z2-T3": ["t1", "t2"]}
    assert not any(p.name == cost_hard.PIN for p in root.glob("*/*/*/*"))


def test_pin_is_first_writer_wins(tmp_path):
    root = tmp_path / "r"
    assert cost_hard.pin_start_tree("Z2-T3", "a", root) == "a"
    assert cost_hard.pin_start_tree("Z2-T3", "b", root) == "a"
    assert sorted(p.name for p in (root / "Z2-T3").iterdir()) == [cost_hard.PIN]


def test_evaluation_on_another_start_tree_voids_the_run(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "image_digest", lambda tag: f"sha256:{tag}")
    chain = ce.load_chain("Z2")
    rd = _hard_run(tmp_path, "Z2-T3")

    def execute(argv, timeout):
        out = rd / "eval"
        (out / "report.json").write_text(json.dumps(_report(chain, 3)))
        (out / "start_tree").write_text("other")  # the image changed since the run
        (out / "post_tree").write_text("p2")
        (out / "eval_done").write_text("done")
        return 0

    r = cost_hard.evaluate_run(rd, execute=execute, checker_dir=tmp_path)
    assert r["tree_check"]["start"] is False
    assert r["eval_error"] == "start_tree_mismatch" and r["correct"] is None
    assert r["eval_image_digest"] == "sha256:aa-actual:R"
    assert "image_digest" in r
    # left out of the tables, and the summary says why
    s = cs.summarise([r], boot=10)
    assert s["n_runs"] == 0 and len(s["warnings"]) == 1
    assert "Z2-T3: 1 run(s) left out" in s["warnings"][0]
    assert "Harness warnings" in cs.render_markdown(s, cs.TITLES["hard"])


def test_summary_warns_on_two_start_trees_for_a_step():
    rows = [_r("Z2-T3", "haiku", i, True, 0.1, "hard") | {"start_tree": t}
            for i, t in enumerate(("s1", "s1", "s2"))]
    s = cs.summarise(rows, boot=10)
    assert s["n_runs"] == 3
    assert s["warnings"] == ["Z2-T3: counted runs started from 2 different trees (s1, s2)"]


PHASE1_TIERS_3AC34ED = list(cost_run.TIERS)  # summary.json keys before the hard arm
PHASE1_CELLS_3AC34ED = [*cost_run.TIERS, "all"]


def test_phase1_summary_json_keys_are_those_of_3ac34ed():
    s = cs.summarise([r for r in _rows() if "arm" not in r], boot=10)
    assert list(s) == ["agents", "models", "tiers", "n_runs", "cells", "pairs"]
    assert list(s["tiers"]) == PHASE1_TIERS_3AC34ED
    assert list(s["cells"]) == PHASE1_CELLS_3AC34ED


def test_partial_phase1_summary_keeps_all():
    # one phase-1 tier only (e.g. --tasks easy, or mid-run): "all" rows and pair ratios
    # stay, as before the hard arm
    rows = [r for r in _rows() if "arm" not in r]
    assert len({cost_run.TASK_TIER[r["task"]] for r in rows}) == 1
    s = cs.summarise(rows, boot=10)
    assert s["cells"]["all"]["haiku"]["n"] == 2
    assert "all" in s["pairs"]["haiku->opus"]["tiers"]
    assert "## all\n" in cs.render_markdown(s)


@pytest.mark.parametrize("arm,hint", [("phase1", False), ("hard", True)])
def test_runs_hard_only_with_arm_both(arm, hint, tmp_path, capsys, monkeypatch):
    from aa import cli
    monkeypatch.setattr(cs, "write_summary", lambda *a, **k: pytest.fail("must not write"))
    a = build_parser().parse_args(["cost", "summary", "--arm", arm,
                                   "--runs-hard", str(tmp_path)])
    assert cli._cmd_cost_summary(a) == 2
    err = capsys.readouterr().err
    assert "--runs-hard only applies to --arm both" in err
    assert ("--runs" in err.split("both", 1)[1]) is hint
