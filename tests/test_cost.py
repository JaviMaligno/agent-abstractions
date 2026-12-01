"""Cost-per-task study: billed-kind parsing, list-price cost, the cost run mode and its
summary (docs/specs/2026-12-01-cost-per-task-design.md)."""
import json
import math
from pathlib import Path

import pytest

from aa import config, cost_run, runner
from aa.agents import parse_claude_stream, parse_codex_stream, parse_stream
from aa.cli import build_parser
from aa.cost import cost_breakdown, cost_usd, load_prices
from aa import cost_summary as cs

F = Path(__file__).parent / "fixtures"
LOOT_C = "/work/actual/packages/loot-core"


def _lines(name):
    return (F / name).read_text().splitlines()


def _cl(*evs):
    return [json.dumps(e) for e in evs]


# --------------------------------------------------------------------------- agents

def test_old_studies_keep_three_agents_and_cost_has_six():
    assert config.AGENTS == ("claude", "codex", "haiku")
    assert set(config.COST_AGENTS) == {"haiku", "claude", "opus", "codex", "terra", "sol"}
    assert config.MODELS["opus"] == "claude-opus-5-5"
    assert config.MODELS["terra"] == "gpt-6.1-terra" and config.MODELS["sol"] == "gpt-6.1-sol"
    assert [config.engine(a) for a in ("opus", "terra", "sol")] == ["claude", "codex", "codex"]
    # every cost agent has a price
    assert all(config.MODELS[a] in load_prices() for a in config.COST_AGENTS)


@pytest.mark.parametrize("agent,ref", [("opus", "claude"), ("terra", "codex"), ("sol", "codex")])
def test_new_agents_same_flags_as_their_engine(agent, ref):
    swap = lambda s: s.replace(config.MODELS[ref], config.MODELS[agent])  # noqa: E731
    assert runner.agent_command(agent) == swap(runner.agent_command(ref))
    assert f"{config.EFFORT}" in runner.agent_command(agent)
    assert runner.container_script(agent) == swap(runner.container_script(ref))
    assert runner.CLI_VERSIONS[agent] == runner.CLI_VERSIONS[ref]


def test_old_cli_commands_reject_cost_only_agents():
    p = build_parser()
    for argv in (["run", "--agent", "opus"], ["run-one", "--agent", "sol", "--cond", "A",
                                               "--task", "t"], ["chain", "run", "--agent", "terra"]):
        with pytest.raises(SystemExit):
            p.parse_args(argv)


def test_dockerfile_pins_match_runner():
    text = (config.ROOT / "substrate" / "docker" / "Dockerfile").read_text()
    assert f"@anthropic-ai/claude-code@{runner.CLAUDE_CLI_VERSION}" in text
    assert f"@openai/codex@{runner.CODEX_CLI_VERSION}" in text
    assert (f"LABEL aa.claude-code={runner.CLAUDE_CLI_VERSION} "
            f"aa.codex={runner.CODEX_CLI_VERSION}") in text
    assert runner.CLAUDE_CLI_VERSION == "2.1.333" and runner.CODEX_CLI_VERSION == "0.172.0"


# --------------------------------------------------------------------------- parsing

def test_claude_fixture_billed_kinds():
    u, outcome = parse_claude_stream(_lines("claude-stream-ok.jsonl"))
    assert outcome == "ok"
    # old normalised fields unchanged
    assert (u.input_tokens, u.cached_input_tokens, u.output_tokens) == (48955, 34751, 144)
    assert (u.fresh_input_tokens, u.cache_write_tokens, u.cache_read_tokens) == (4, 14200, 34751)
    assert (u.cache_write_1h_tokens, u.cache_write_5m_tokens) == (14200, 0)
    assert u.cli_cost_usd == pytest.approx(0.0651982)
    assert u.reasoning_output_tokens == 0
    # two API requests, prompts from the assistant events
    assert [r["cache_read"] for r in u.requests] == [10341, 24410]
    assert [r["cache_write_1h"] for r in u.requests] == [14069, 131]


def test_claude_wakes_sum_cost_and_kinds():
    res = lambda n, cost, u: {"type": "result", "subtype": "success", "is_error": False,  # noqa: E731
                              "num_turns": n, "result": "done", "total_cost_usd": cost, "usage": u}
    u, _ = parse_claude_stream(_cl(
        res(3, 0.30, {"input_tokens": 10, "cache_creation_input_tokens": 100,
                     "cache_read_input_tokens": 1000, "output_tokens": 50}),
        res(1, 0.35, {"input_tokens": 1, "cache_creation_input_tokens": 20,
                      "cache_creation": {"ephemeral_1h_input_tokens": 15},
                      "cache_read_input_tokens": 300, "output_tokens": 5,
                      "output_tokens_details": {"thinking_tokens": 2}})))
    # total_cost_usd is a running total: the latest value, not 0.30 + 0.35
    assert u.cli_cost_usd == pytest.approx(0.35)
    assert (u.fresh_input_tokens, u.cache_write_tokens, u.cache_read_tokens) == (11, 120, 1300)
    # no TTL split -> 5 min; a split covering part -> remainder 5 min
    assert (u.cache_write_5m_tokens, u.cache_write_1h_tokens) == (105, 15)
    assert u.input_tokens == 11 + 120 + 1300 and u.output_tokens == 55
    assert u.reasoning_output_tokens == 2 and u.turns == 4


def test_claude_without_cost_field_and_with_odd_new_fields():
    u, outcome = parse_claude_stream(_cl(
        {"type": "system", "subtype": "init", "new_thing": {"x": 1}},
        {"type": "assistant", "message": {"id": "m1", "model": "claude-opus-5-5", "content": [],
                                          "usage": {"input_tokens": "7", "cache_read_input_tokens":
                                                    {"weird": 1}, "server_tool_use": [1]}}},
        {"type": "brand_new_event", "payload": 3},
        {"type": "result", "subtype": "success", "is_error": False, "num_turns": 1,
         "result": "ok", "total_cost_usd": "n/a",
         "usage": {"input_tokens": 7, "cache_read_input_tokens": None, "output_tokens": 3,
                   "cache_creation": "not-a-dict", "iterations": [{"a": 1}]}}))
    assert outcome == "ok"
    assert u.cli_cost_usd is None
    assert (u.fresh_input_tokens, u.cache_read_tokens, u.output_tokens) == (7, 0, 3)
    assert u.requests == [{"fresh": 7, "cache_write_5m": 0, "cache_write_1h": 0,
                           "cache_read": 0, "output": 0, "model": "claude-opus-5-5"}]


def test_codex_fixture_billed_kinds():
    u, _ = parse_codex_stream(_lines("codex-ok.jsonl"))
    assert (u.input_tokens, u.cached_input_tokens, u.output_tokens) == (19256, 11008, 20)
    assert (u.fresh_input_tokens, u.cache_read_tokens, u.cache_write_tokens) == (8248, 11008, 0)
    assert u.reasoning_output_tokens == 0 and u.cli_cost_usd is None and u.requests == []


def test_codex_cache_writes_and_reasoning_and_killed_run():
    u, _ = parse_codex_stream(_cl(
        {"type": "item.completed", "item": {"id": "a", "type": "agent_message", "text": "x"}},
        {"type": "turn.completed", "usage": {"input_tokens": 1000, "cached_input_tokens": 600,
                                             "cache_write_input_tokens": 100, "output_tokens": 80,
                                             "reasoning_output_tokens": 50, "new_field": {}}}))
    assert (u.fresh_input_tokens, u.cache_read_tokens, u.cache_write_tokens) == (300, 600, 100)
    assert u.reasoning_output_tokens == 50
    killed, _ = parse_codex_stream(_cl(
        {"type": "item.completed", "item": {"id": "a", "type": "command_execution",
                                            "command": "ls"}}))
    assert killed.fresh_input_tokens is None and killed.cache_read_tokens is None


def test_new_agents_parse_like_their_engine():
    lines = _lines("claude-stream-ok.jsonl")
    assert parse_stream("opus", lines) == parse_stream("claude", lines)
    lines = _lines("codex-ok.jsonl")
    assert parse_stream("sol", lines) == parse_stream("terra", lines) == parse_stream("codex", lines)


# --------------------------------------------------------------------------- cost_usd

def _usage(**kw):
    base = {"input_tokens": 0, "output_tokens": 0, "cached_input_tokens": 0,
            "fresh_input_tokens": 0, "cache_write_tokens": 0, "cache_write_5m_tokens": 0,
            "cache_write_1h_tokens": 0, "cache_read_tokens": 0, "requests": []}
    return base | kw


def test_cost_sonnet_fixture_by_hand():
    from dataclasses import asdict
    u, _ = parse_claude_stream(_lines("claude-stream-ok.jsonl"))
    b = cost_breakdown("claude-sonnet-5-5", asdict(u))
    # 4 fresh x 2.00 + 14200 1h writes x 4.00 + 34751 reads x 0.10 + 144 out x 10.00 (per M)
    assert b["cost_usd"] == pytest.approx((4 * 2 + 14200 * 4 + 34751 * 0.10 + 144 * 10) / 1e6)
    # modelUsage holds only the main model and equals the main loop here
    assert b["basis"] == "model_usage" and b["long_context_basis"] == "none"
    assert b["other_models_cost_usd"] == 0 and b["unpriced_models"] == {}


def test_cost_codex_short_tier_assumed_and_30m_writes():
    u = _usage(input_tokens=1000, output_tokens=80, fresh_input_tokens=300,
               cache_write_tokens=100, cache_read_tokens=600)
    b = cost_breakdown("gpt-6.1-terra", u)
    assert b["long_context_basis"] == "assumed_short"
    assert b["cost_usd"] == pytest.approx((300 * 1.00 + 100 * 1.25 + 600 * 0.05 + 80 * 5.00) / 1e6)


def test_cost_haiku_long_context_per_request():
    # two requests: 50K prompt (short) and 150K prompt (long, > 100K)
    reqs = [{"fresh": 10_000, "cache_write_5m": 0, "cache_write_1h": 0, "cache_read": 40_000,
             "output": 100},
            {"fresh": 30_000, "cache_write_5m": 0, "cache_write_1h": 20_000,
             "cache_read": 100_000, "output": 300}]
    u = _usage(input_tokens=200_000, output_tokens=1000, fresh_input_tokens=40_000,
               cache_write_tokens=20_000, cache_write_1h_tokens=20_000,
               cache_read_tokens=140_000, requests=reqs)
    b = cost_breakdown("claude-haiku-5-5", u)
    assert b["long_context_basis"] == "per_request"
    fresh = 10_000 * 0.10 + 30_000 * 0.50
    writes = 20_000 * 1.00          # all 1h writes are in the long request
    reads = 40_000 * 0.01 + 100_000 * 0.05
    out = 1000 * (0.25 * 0.50 + 0.75 * 2.50)  # output split by the snapshots 100 / 300
    assert b["cost_usd"] == pytest.approx((fresh + writes + reads + out) / 1e6)
    # the same tokens with no per-request data: everything at the short tier
    short = cost_usd("claude-haiku-5-5", u | {"requests": []})
    assert short == pytest.approx((40_000 * 0.10 + 20_000 * 0.20 + 140_000 * 0.01
                                   + 1000 * 0.50) / 1e6)


def test_cost_openai_long_tier_when_requests_given():
    reqs = [{"fresh": 300_000, "cache_read": 0, "output": 10}]
    u = _usage(input_tokens=300_000, output_tokens=10, fresh_input_tokens=300_000, requests=reqs)
    assert cost_usd("gpt-6-luna", u) == pytest.approx((300_000 * 0.20 + 10 * 0.75) / 1e6)


def test_cost_legacy_missing_scale_and_unknown_model():
    legacy = {"input_tokens": 1000, "cached_input_tokens": 400, "output_tokens": 10}
    b = cost_breakdown("claude-opus-5-5", legacy)
    assert b["basis"] == "legacy"
    assert b["cost_usd"] == pytest.approx((600 * 4.00 + 400 * 0.20 + 10 * 20.00) / 1e6)
    assert cost_usd("claude-opus-5-5", legacy, scale=2.0) == pytest.approx(2 * b["cost_usd"])
    assert cost_usd("gpt-6-luna", {"input_tokens": None, "output_tokens": None}) is None
    with pytest.raises(ValueError):
        cost_usd("gpt-7", legacy)


# --------------------------------------------------------------------------- cost run

def test_tiers_and_task_resolution():
    assert sum(len(v) for v in cost_run.TIERS.values()) == 15
    assert all((config.TASKS / t / "task.json").exists() for t in cost_run.ALL_TASKS)
    order = cost_run.interleaved_tasks()
    assert [cost_run.TASK_TIER[t] for t in order[:3]] == ["easy", "medium", "hard"]
    assert cost_run.resolve_tasks("hard,issue-1827") == [
        t for t in order if t in set(cost_run.TIERS["hard"]) | {"issue-1827"}]
    with pytest.raises(ValueError):
        cost_run.resolve_tasks("nope")
    assert cost_run.resolve_agents("all") == list(config.COST_AGENTS)
    with pytest.raises(ValueError):
        cost_run.resolve_agents("claude,gemini")
    assert cost_run.WALL_LIMIT_S == 900 and cost_run.CONCURRENCY == 2


def test_queue_is_rep_major_and_balanced():
    agents, tasks = ["haiku", "opus", "terra"], cost_run.interleaved_tasks()
    q = cost_run.build_queue(agents, tasks, 3)
    assert len(q) == 3 * len(tasks) * len(agents)
    assert [j.pass_idx for j in q] == sorted(j.pass_idx for j in q)
    cells = len(tasks) * len(agents)
    for rep in range(3):
        block = q[rep * cells:(rep + 1) * cells]
        assert {(j.task, j.agent) for j in block} == {(t, a) for t in tasks for a in agents}
    assert all(j.cond == "A" for j in q)
    assert q == cost_run.build_queue(agents, tasks, 3)  # seeded


def _write_agent(d: Path, status: str, **kw):
    d.mkdir(parents=True, exist_ok=True)
    (d / "agent.json").write_text(json.dumps({"status": status, **kw}))
    return d


def test_cost_run_resumes_skips_final_and_retries_infra(tmp_path):
    root = tmp_path / "runs-cost"
    agents, tasks = ["haiku", "sol"], ["53dae19f70", "issue-5012"]
    # already finished: skipped; infra and infra_exhausted: rerun
    _write_agent(cost_run.run_dir("53dae19f70", "haiku", 0, root), "ok")
    _write_agent(cost_run.run_dir("53dae19f70", "sol", 0, root), "infra_exhausted")
    _write_agent(cost_run.run_dir("issue-5012", "haiku", 0, root), "infra")
    calls, flaky = [], {("issue-5012", "sol", 0): 1}

    def fake_run(job):
        calls.append((job.task, job.agent, job.pass_idx))
        d = cost_run.run_dir(job.task, job.agent, job.pass_idx, root)
        key = (job.task, job.agent, job.pass_idx)
        if flaky.get(key):
            flaky[key] -= 1
            return _write_agent(d, "infra")
        return _write_agent(d, "ok")

    sched = cost_run.make_scheduler(agents, tasks, 2, workers=1, root=root, run=fake_run,
                                    log=lambda s: None)
    sched.sleep = lambda s: None
    res = sched.execute()
    assert ("53dae19f70", "haiku", 0) not in calls
    assert calls.count(("issue-5012", "sol", 0)) == 2  # infra, then retried
    assert ("53dae19f70", "sol", 0) in calls and ("issue-5012", "haiku", 0) in calls
    assert set(res.values()) == {"ok"} and len(res) == 8
    assert (root / "issue-5012" / "sol" / "1" / "agent.json").exists()
    # every rep-0 cell ran before any rep-1 cell (single worker; the infra retry aside)
    first = [c for c in calls if c != ("issue-5012", "sol", 0)]
    assert [c[2] for c in first] == sorted(c[2] for c in first)


def test_run_job_uses_cost_layout_and_limits(tmp_path, monkeypatch):
    seen = {}

    def fake_run_one(agent, cond, task, rep, **kw):
        seen.update(kw, agent=agent, cond=cond, task=task, rep=rep)
        return kw["out_dir"]

    monkeypatch.setattr(runner, "run_one", fake_run_one)
    job = runner.Job("opus", "A", "issue-3218", 2)
    out = cost_run.run_job(job, tmp_path)
    assert out == tmp_path / "issue-3218" / "opus" / "2"
    assert seen["wall_limit_s"] == 900 and seen["name_prefix"] == "aa-cost"
    assert seen["extra"]["tier"] == "hard" and seen["extra"]["rep"] == 2
    argv = runner.docker_argv("opus", "A", "t", 2, tmp_path / "p", tmp_path / "o",
                              name_prefix="aa-cost")
    assert argv[argv.index("--name") + 1] == "aa-cost-opus-A-t-2"


def _task(root: Path, tid: str) -> None:
    d = root / tid
    (d / "hidden" / "packages/loot-core/src/a.test.ts").parent.mkdir(parents=True)
    (d / "hidden" / "packages/loot-core/src/a.test.ts").write_text("test")
    (d / "revert.A.patch").write_text("")
    (d / "task.json").write_text(json.dumps({
        "id": tid, "hidden_tests": ["packages/loot-core/src/a.test.ts"],
        "per_condition": {"A": {"revert_patch": "revert.A.patch"}}}))


def test_cost_evaluate_clean_pass_only(tmp_path):
    from dataclasses import asdict
    tasks = tmp_path / "tasks"
    _task(tasks, "issue-3218")
    u, _ = parse_claude_stream(_lines("claude-stream-ok.jsonl"))
    rd = _write_agent(tmp_path / "runs-cost" / "issue-3218" / "claude" / "0", "ok",
                      agent="claude", task="issue-3218", cond="A", **{"pass": 0},
                      model="claude-sonnet-5-5", usage=asdict(u), wall_s=12.5)
    scripts = []

    def fake_execute(argv, timeout):
        scripts.append(argv[-1])
        out = rd / "eval"  # mounted at /out
        assert f"{out}:/out" in argv
        (out / "report.json").write_text(json.dumps({"testResults": [{
            "name": f"{LOOT_C}/src/a.test.ts", "status": "passed",
            "assertionResults": [{"fullName": "a works", "status": "passed"}]}]}))
        (out / "eval_done").write_text("done")
        return 0

    r = cost_run.evaluate_run(rd, tasks_root=tasks, execute=fake_execute,
                              checker_dir=tmp_path)
    assert "AA_PROBE_OUT" not in scripts[0] and "yarn lint" not in scripts[0]
    assert r["correct"] is True and r["tier"] == "hard" and r["status"] == "ok"
    assert r["tokens"]["cache_write_1h"] == 14200 and r["cli_cost_usd"] == pytest.approx(0.0651982)
    assert r["cost_usd"] == pytest.approx((4 * 2 + 14200 * 4 + 34751 * 0.10 + 144 * 10) / 1e6)
    assert json.loads((rd / "result.json").read_text())["correct"] is True
    assert cost_run.pending_runs(tmp_path / "runs-cost") == []


def test_cost_evaluate_infra_and_unevaluated(tmp_path):
    root = tmp_path / "runs-cost"
    _write_agent(root / "t" / "sol" / "0", "infra", agent="sol", task="t")
    ex = _write_agent(root / "t" / "sol" / "1", "infra_exhausted", agent="sol", task="t",
                      usage={"input_tokens": None, "output_tokens": None})
    assert cost_run.pending_runs(root) == [ex]
    r = cost_run.evaluate_run(ex)
    assert r["status"] == "infra" and r["correct"] is False and r["cost_usd"] is None
    assert cost_run.evaluate_run(root / "t" / "sol" / "0") is None


@pytest.mark.parametrize("argv,func", [
    (["cost", "run", "--agents", "haiku,opus", "--reps", "5", "--tasks", "hard"], "_cmd_cost_run"),
    (["cost", "evaluate", "--force"], "_cmd_cost_evaluate"),
    (["cost", "summary", "--bootstrap", "10"], "_cmd_cost_summary"),
])
def test_cost_cli_routes(argv, func):
    a = build_parser().parse_args(argv)
    assert a.func.__name__ == func


# --------------------------------------------------------------------------- summary

def _r(task, agent, rep, correct, cost, status="ok", turns=10):
    return {"task": task, "tier": cost_run.TASK_TIER.get(task), "agent": agent,
            "model": config.MODELS[agent], "rep": rep, "status": status, "correct": correct,
            "cost_usd": cost, "usage": {}, "turns": turns, "tool_calls": turns - 1,
            "wall_s": 100.0, "cli_cost_usd": None,
            "tokens": {"fresh_input": 10, "cache_write": 20, "cache_read": 30, "output": 5,
                       "reasoning_output": None}}


E1, E2, H1 = "53dae19f70", "208283a517", "issue-5012"


def _synthetic():
    rows = []
    # haiku: cheap, solves easy always, hard 1/4
    for t in (E1, E2):
        rows += [_r(t, "haiku", i, True, 0.10) for i in range(2)]
    rows += [_r(H1, "haiku", i, i == 0, 0.20) for i in range(4)]
    # opus: dear, solves everything
    for t in (E1, E2):
        rows += [_r(t, "opus", i, True, 1.00) for i in range(2)]
    rows += [_r(H1, "opus", i, True, 0.40) for i in range(4)]
    rows.append(_r(H1, "opus", 9, False, 5.0, status="infra"))  # not counted
    return rows


def test_cell_math():
    s = cs.summarise(_synthetic(), boot=50)
    h = s["cells"]["hard"]["haiku"]
    assert (h["n"], h["solved"]) == (4, 1)
    assert h["mean_cost"] == pytest.approx(0.20)
    assert h["cost_per_solved"] == pytest.approx(0.80)
    assert h["cost_of_pass"] == pytest.approx(0.20 / 0.25)
    o = s["cells"]["all"]["opus"]
    assert o["n"] == 8 and o["cost_per_solved"] == pytest.approx((4 * 1.0 + 4 * 0.4) / 8)
    assert s["cells"]["easy"]["haiku"]["cost_per_solved"] == pytest.approx(0.10)
    assert s["n_runs"] == 16


def test_pair_compare_escalation_sensitivity():
    s = cs.summarise(_synthetic(), boot=200)
    hard = s["pairs"]["haiku->opus"]["tiers"]["hard"]
    c = hard["compare"]
    assert c["cps_ratio"] == pytest.approx(0.40 / 0.80)  # opus cheaper per solved on hard
    assert c["success_diff"] == pytest.approx(0.75)
    assert c["cps_ratio_ci"] == [pytest.approx(0.5), pytest.approx(0.5)]  # one task
    e = hard["escalation"]
    # rep 0: haiku solves (0.20); reps 1-3: haiku fails, opus solves (0.20 + 0.40 each)
    assert e["success"] == 1.0 and e["escalated"] == 3
    assert e["mean_cost"] == pytest.approx((0.20 + 3 * 0.60) / 4)
    assert e["cost_per_solved"] == pytest.approx((0.20 + 3 * 0.60) / 4)
    sen = hard["sensitivity"]
    assert sen["break_even_scale"] == pytest.approx(2.0)
    assert sen["ratio_by_scale"]["2.0"] == pytest.approx(1.0)
    easy = s["pairs"]["haiku->opus"]["tiers"]["easy"]["compare"]
    assert easy["cps_ratio"] == pytest.approx(10.0) and easy["tasks"] == 2
    lp = s["pairs"]["haiku->opus"]["list_price_ratio"]
    assert lp["output"] == pytest.approx(40.0)


def test_summary_handles_unsolved_and_writes_files(tmp_path):
    rows = [_r(H1, "codex", i, False, 0.05) for i in range(3)]
    rows += [_r(H1, "sol", i, i < 2, 0.30) for i in range(3)]
    s = cs.summarise(rows, boot=20)
    cx = s["cells"]["hard"]["codex"]
    assert math.isinf(cx["cost_per_solved"]) and cx["unsolved_tasks"] == 1
    assert math.isinf(cx["cost_of_pass"]) and cx["cost_of_pass_solved_tasks"] is None
    p = s["pairs"]["codex->sol"]["tiers"]["hard"]
    assert p["compare"]["cps_ratio"] == 0.0  # x / inf
    assert math.isinf(p["sensitivity"]["break_even_scale"])
    # files, with inf made JSON-safe
    root = tmp_path / "runs-cost"
    for r in rows:
        d = root / r["task"] / r["agent"] / str(r["rep"])
        d.mkdir(parents=True)
        (d / "result.json").write_text(json.dumps(r))
    j, m = cs.write_summary(root, tmp_path / "out", boot=20)
    data = json.loads(j.read_text())
    assert data["cells"]["hard"]["codex"]["cost_per_solved"] == "inf"
    assert "codex->sol" in m.read_text() and "| inf |" in m.read_text()


def test_summary_recomputes_cost_from_usage():
    u = _usage(input_tokens=1000, output_tokens=100, fresh_input_tokens=1000)
    r = _r(E1, "terra", 0, True, cost=999.0) | {"usage": u}
    assert cs.run_cost(r) == pytest.approx((1000 * 1.00 + 100 * 5.00) / 1e6)
    assert cs.run_cost(_r(E1, "terra", 0, True, cost=0.5)) == 0.5  # no usage: stored value


# --------------------------------------------------------------------------- review fixes

def _res(n, cost, usage, model_usage=None, since=None):
    ev = {"type": "result", "subtype": "success", "is_error": False, "num_turns": n,
          "result": "done", "total_cost_usd": cost, "usage": usage}
    if model_usage is not None:
        ev["modelUsage"] = model_usage
    if since is not None:
        ev["model_usage_since_last_result"] = since
    return ev


def _mu(i, w, r, o):
    return {"inputTokens": i, "cacheCreationInputTokens": w, "cacheReadInputTokens": r,
            "outputTokens": o}


def test_cli_cost_is_the_latest_running_total_not_a_sum():
    u, _ = parse_claude_stream(_cl(
        _res(3, 0.30, {"input_tokens": 1, "output_tokens": 1}),
        _res(1, 0.35, {"input_tokens": 1, "output_tokens": 1})))
    assert u.cli_cost_usd == pytest.approx(0.35)
    # a zeroed crash result after the real ones does not erase the total
    u, _ = parse_claude_stream(_cl(
        _res(3, 0.30, {"input_tokens": 1, "output_tokens": 1}),
        _res(0, 0.0, {"input_tokens": 0, "output_tokens": 0})))
    assert u.cli_cost_usd == pytest.approx(0.30)


def test_real_multi_result_stream_cost_is_cumulative():
    u, _ = parse_claude_stream(_lines("study3/claude-RL-Z4-T1-multi-result.jsonl"))
    assert u.cli_cost_usd == pytest.approx(0.4796862, abs=1e-6)  # last result, not 1.32
    assert u.model_usage_basis == "cumulative"
    # the latest modelUsage equals the summed per-segment main-loop usage
    assert u.model_usage["claude-sonnet-5-5"]["output"] == u.output_tokens == 10688


def test_model_usage_includes_subagent_models_and_prices_them():
    from dataclasses import asdict
    main_loop = {"input_tokens": 100, "cache_creation_input_tokens": 1000,
                 "cache_creation": {"ephemeral_1h_input_tokens": 1000},
                 "cache_read_input_tokens": 10_000, "output_tokens": 500}
    mu = {"claude-opus-5-5": _mu(150, 1500, 12_000, 700),       # main + an Opus subagent
          "claude-haiku-5-5": _mu(2000, 4000, 50_000, 3000)}    # Haiku helpers
    u, _ = parse_claude_stream(_cl(_res(5, 1.0, main_loop, mu)))
    assert u.model_usage["claude-haiku-5-5"]["output"] == 3000
    b = cost_breakdown("claude-opus-5-5", asdict(u))
    opus = (150 * 4 + 1500 * 8 + 12_000 * 0.20 + 700 * 20) / 1e6   # all writes 1 h
    haiku = (2000 * 0.10 + 4000 * 0.20 + 50_000 * 0.01 + 3000 * 0.50) / 1e6
    assert b["basis"] == "model_usage"
    assert b["main_model_cost_usd"] == pytest.approx(opus)
    assert b["other_models_cost_usd"] == pytest.approx(haiku)
    assert b["cost_usd"] == pytest.approx(opus + haiku)
    assert set(b["by_model"]) == {"claude-opus-5-5", "claude-haiku-5-5"}
    # the main-loop-only price would have missed both the subagent and the helpers
    loop_only = (100 * 4 + 1000 * 8 + 10_000 * 0.20 + 500 * 20) / 1e6
    assert b["cost_usd"] > loop_only


def test_model_usage_since_last_result_is_summed_and_tail_added():
    s1 = {"claude-sonnet-5-5": _mu(10, 100, 1000, 50)}
    s2 = {"claude-sonnet-5-5": _mu(1, 20, 300, 5), "claude-haiku-5-5-20261001": _mu(5, 0, 0, 7)}
    u, _ = parse_claude_stream(_cl(
        _res(3, 0.5, {"input_tokens": 10, "output_tokens": 50}, {"x": {}}, s1),
        _res(1, 0.6, {"input_tokens": 1, "output_tokens": 5}, {"x": {}}, s2),
        {"type": "assistant", "message": {"id": "m9", "model": "claude-sonnet-5-5",
                                          "content": [], "usage": {"input_tokens": 4,
                                                                   "output_tokens": 2}}}))
    assert u.model_usage_basis == "since_last_result"
    assert u.model_usage["claude-sonnet-5-5"] == {"fresh": 15, "cache_write": 120,
                                                  "cache_read": 1300, "output": 57}
    # a dated id is priced as its base model
    from dataclasses import asdict
    b = cost_breakdown("claude-sonnet-5-5", asdict(u))
    assert b["by_model"]["claude-haiku-5-5"]["cost_usd"] == pytest.approx((5 * 0.10 + 7 * 0.50) / 1e6)


def test_unpriced_helper_model_is_listed_not_silently_priced():
    usage = _usage(input_tokens=10, output_tokens=1, fresh_input_tokens=10,
                   model_usage={"claude-sonnet-5-5": {"fresh": 10, "cache_write": 0,
                                                      "cache_read": 0, "output": 1},
                                "mystery-model": {"fresh": 99, "cache_write": 0,
                                                  "cache_read": 0, "output": 9}})
    b = cost_breakdown("claude-sonnet-5-5", usage)
    assert "mystery-model" in b["unpriced_models"]
    assert b["cost_usd"] == pytest.approx((10 * 2 + 10) / 1e6)


def test_timeout_with_passing_hidden_tests_is_not_correct():
    meta = {"agent": "claude", "task": "issue-3218", "status": "timeout", "pass": 0,
            "usage": {"input_tokens": 10, "output_tokens": 1}}
    r = cost_run.assemble_result(meta, {"correct": True}, None)
    assert r["correct"] is False and r["hidden_pass_despite_timeout"] is True
    ok = cost_run.assemble_result(meta | {"status": "ok"}, {"correct": True}, None)
    assert ok["correct"] is True and ok["hidden_pass_despite_timeout"] is False
    s = cs.summarise([_r(H1, "claude", 0, r["correct"], 1.0, status="timeout"),
                      _r(H1, "claude", 1, True, 1.0)], boot=10)
    c = s["cells"]["hard"]["claude"]
    assert (c["n"], c["solved"], c["timeouts"]) == (2, 1, 1)


def test_killed_codex_runs_are_imputed_not_free():
    rows = [_r(H1, "codex", 0, True, 1.0), _r(H1, "codex", 1, True, 1.0),
            _r(H1, "codex", 2, False, 3.0, status="timeout"),
            _r(H1, "codex", 3, False, None, status="timeout"),
            _r(H1, "codex", 4, False, None, status="timeout")]
    c = cs.summarise(rows, boot=10)["cells"]["hard"]["codex"]
    assert c["n_cost_missing"] == 2 and c["n_cost_imputed"] == 2
    # imputed at the cell's timeout mean (3.0): (1 + 1 + 3 + 3 + 3) / 2 solved
    assert c["cost_per_solved"] == pytest.approx(11.0 / 2)
    # without imputation the two runs leave numerator and attempts alike
    assert c["cost_per_solved_observed"] == pytest.approx(5.0 / 2)
    # never the old $0 answer (5.0 / 2 counted with 5 attempts)
    md = cs.render_markdown(cs.summarise(rows, boot=10))
    assert "2 of 5 runs without usage, 2 imputed" in md


def test_unimputable_missing_cost_is_left_out_not_zero():
    rows = [_r(H1, "sol", 0, True, None, status="ok")]
    c = cs.summarise(rows, boot=10)["cells"]["hard"]["sol"]
    assert c["n_cost_unimputable"] == 1 and math.isinf(c["cost_per_solved"])


def test_cost_of_pass_inf_when_a_task_is_unsolved_and_common_tasks_for_pairs():
    rows = [_r(E1, "haiku", i, True, 0.10) for i in range(2)]
    rows += [_r(H1, "haiku", i, False, 0.10) for i in range(2)]
    rows += [_r(E1, "opus", i, True, 1.0) for i in range(2)]
    rows += [_r(H1, "opus", i, True, 2.0) for i in range(2)]
    s = cs.summarise(rows, boot=20)
    h = s["cells"]["all"]["haiku"]
    assert math.isinf(h["cost_of_pass"]) and h["unsolved_tasks"] == 1
    assert h["cost_of_pass_solved_tasks"] == pytest.approx(0.10)
    cop = s["pairs"]["haiku->opus"]["tiers"]["all"]["compare"]["cop_common"]
    assert cop["tasks"] == 1 and cop["ratio"] == pytest.approx(10.0)


def test_bootstrap_counts_undefined_draws():
    # task E1: nobody solves; task H1: both solve. Draws of only E1 are undefined.
    rows = [_r(E1, "haiku", 0, False, 0.1), _r(E1, "opus", 0, False, 1.0),
            _r(H1, "haiku", 0, True, 0.1), _r(H1, "opus", 0, True, 1.0)]
    c = cs.summarise(rows, boot=400)["pairs"]["haiku->opus"]["tiers"]["all"]["compare"]
    assert 50 < c["cps_ratio_n_undefined"] < 150   # ~1/4 of the draws
    assert c["cps_ratio_ci_unreliable"] is True
    assert c["success_diff_n_undefined"] == 0 and c["success_diff_ci_unreliable"] is False


def test_recorded_cli_version_reads_the_image(monkeypatch):
    monkeypatch.setattr(runner, "image_cli_versions",
                        lambda tag: {"claude": "2.1.333", "codex": "0.172.0"})
    assert runner.recorded_cli_version("opus", "A") == ("2.1.333", "image_label")
    assert runner.image_cli_problem("A") is None
    monkeypatch.setattr(runner, "image_cli_versions", lambda tag: {})  # pre-bump image
    assert runner.recorded_cli_version("claude", "R") == ("2.1.289", "unlabelled_image")
    assert runner.recorded_cli_version("codex", "R") == ("0.159.3", "unlabelled_image")
    assert "rebuild" in runner.image_cli_problem("A")
    monkeypatch.setattr(runner, "image_cli_versions", lambda tag: None)  # not built
    assert runner.recorded_cli_version("sol", "A") == (runner.CODEX_CLI_VERSION, "pin")
    assert "not found" in runner.image_cli_problem("A")


def test_cost_run_refuses_a_stale_image(monkeypatch, capsys):
    from aa import cli
    monkeypatch.setattr(runner, "image_cli_versions", lambda tag: {})
    monkeypatch.setattr(cost_run, "run_all", lambda *a, **k: pytest.fail("must not run"))
    args = build_parser().parse_args(["cost", "run", "--agents", "haiku", "--tasks", "easy"])
    assert cli._cmd_cost_run(args) == 2
    assert "rebuild" in capsys.readouterr().err
