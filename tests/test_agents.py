import json
from pathlib import Path

import pytest

from aa import config, runner
from aa.agents import Usage, classify_infra, parse_claude_stream, parse_codex_stream
from aa.runner import Job, Scheduler, backoff_s, build_queue, classify_status

F = Path(__file__).parent / "fixtures"


def _lines(name: str) -> list[str]:
    return (F / name).read_text().splitlines()


# --------------------------------------------------------------------------- plan tests

@pytest.mark.skip(reason="needs real fixture after setup-token")
def test_claude_ok_has_usage():
    usage, outcome = parse_claude_stream(_lines("claude-stream-ok.jsonl"))
    assert outcome == "ok" and usage.input_tokens > 0 and usage.turns >= 1


def test_claude_usage_limit_is_infra_even_with_exit_0():
    _, outcome = parse_claude_stream(_lines("claude-stream-usage-limit.jsonl"))
    assert outcome == "infra"


def test_codex_ok_and_ratelimit():
    assert parse_codex_stream(_lines("codex-ok.jsonl"))[1] == "ok"
    assert parse_codex_stream(_lines("codex-ratelimit.jsonl"))[1] == "infra"


def test_classify_infra():
    assert classify_infra("Claude AI usage limit reached|1760000000")
    assert classify_infra("Error: 429 Too Many Requests")
    assert classify_infra("You've hit your usage limit")
    assert not classify_infra("Tests failed: 3")


# --------------------------------------------------------------------------- Codex real fixture

def test_codex_ok_usage_from_real_fixture():
    usage, _ = parse_codex_stream(_lines("codex-ok.jsonl"))
    assert usage.input_tokens > 0 and usage.output_tokens > 0
    assert 0 <= usage.cached_input_tokens <= usage.input_tokens
    # Recorded 2026-10-05: gpt-6-luna answered from a guess without running a
    # command, so the real stream has one agent_message and no tool items; the
    # three config-warning `error` items must not make it infra.
    assert (usage.input_tokens, usage.cached_input_tokens, usage.output_tokens) == (19256, 11008, 20)
    assert usage.tool_calls == 0 and usage.turns == 1


def test_codex_counts_tool_items_once():
    lines = _cl(
        {"type": "turn.started"},
        {"type": "item.started", "item": {"id": "i1", "type": "command_execution", "command": "ls"}},
        {"type": "item.completed", "item": {"id": "i1", "type": "command_execution", "command": "ls"}},
        {"type": "item.completed", "item": {"id": "i2", "type": "file_change", "changes": []}},
        {"type": "item.completed", "item": {"id": "i3", "type": "agent_message", "text": "done"}},
        {"type": "turn.completed", "usage": {"input_tokens": 9, "cached_input_tokens": 4, "output_tokens": 3}},
    )
    usage, outcome = parse_codex_stream(lines)
    assert (usage.tool_calls, usage.turns, outcome) == (2, 3, "ok")


def test_codex_truncated_stream_is_infra():
    lines = _lines("codex-ok.jsonl")
    cut = [ln for ln in lines if '"turn.completed"' not in ln]
    assert parse_codex_stream(cut)[1] == "infra"


# --------------------------------------------------------------------------- Claude synthetic streams
# Shapes follow the documented `--output-format stream-json --verbose` events.

def _cl(*events: dict) -> list[str]:
    return [json.dumps(e) for e in events]


def _asst(mid: str, content: list, usage: dict | None = None, model: str = "claude-sonnet-5-5") -> dict:
    msg = {"id": mid, "type": "message", "role": "assistant", "model": model, "content": content}
    if usage is not None:
        msg["usage"] = usage
    return {"type": "assistant", "message": msg}


U1 = {"input_tokens": 10, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 1000,
      "output_tokens": 50}


def test_claude_dedupes_usage_per_message_id_without_result():
    lines = _cl(
        {"type": "system", "subtype": "init"},
        _asst("m1", [{"type": "text", "text": "Let me look."}], U1),
        _asst("m1", [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls"}}], U1),
        {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1"}]}},
        _asst("m2", [{"type": "text", "text": "Done."}], U1),
    )
    usage, outcome = parse_claude_stream(lines)
    assert usage.input_tokens == 2 * 1110 and usage.cached_input_tokens == 2000
    assert usage.output_tokens == 100 and usage.turns == 2 and usage.tool_calls == 1
    assert outcome == "infra"  # no result event: crashed / killed


def test_claude_result_usage_and_num_turns_win():
    lines = _cl(
        _asst("m1", [{"type": "tool_use", "id": "t1", "name": "Read", "input": {}}], U1),
        {"type": "result", "subtype": "success", "is_error": False, "num_turns": 3,
         "result": "Changed foo.ts; tests pass.",
         "usage": {"input_tokens": 5, "cache_creation_input_tokens": 0,
                   "cache_read_input_tokens": 20, "output_tokens": 7}},
    )
    usage, outcome = parse_claude_stream(lines)
    assert (usage.input_tokens, usage.cached_input_tokens, usage.output_tokens) == (25, 20, 7)
    assert usage.turns == 3 and usage.tool_calls == 1 and outcome == "ok"


def test_claude_max_turns_is_timeout():
    lines = _cl({"type": "result", "subtype": "error_max_turns", "is_error": True, "num_turns": 61})
    assert parse_claude_stream(lines)[1] == "timeout"


def test_claude_long_final_answer_mentioning_429_is_ok():
    text = "Implemented retry handling for HTTP 429 responses. " + "Details. " * 80
    lines = _cl({"type": "result", "subtype": "success", "is_error": False, "num_turns": 9,
                 "result": text})
    assert parse_claude_stream(lines)[1] == "ok"


def test_claude_usage_limit_with_is_error_false():
    lines = _cl({"type": "result", "subtype": "success", "is_error": False, "num_turns": 1,
                 "result": "You've hit your usage limit · resets 5pm"})
    assert parse_claude_stream(lines)[1] == "infra"


# --------------------------------------------------------------------------- runner pieces

def test_classify_status():
    u = Usage(turns=5)
    assert classify_status("ok", 0, u) == "ok"
    assert classify_status("infra", 0, u) == "infra"
    assert classify_status("ok", 124, u) == "timeout"
    assert classify_status("infra", 124, u) == "timeout"  # wall clock kill truncates the stream
    assert classify_status("ok", 0, Usage(turns=config.TURN_LIMIT)) == "timeout"
    assert classify_status("ok", None, u) == "infra"
    assert classify_status("ok", 1, Usage()) == "infra"
    assert classify_status("ok", 1, u) == "ok"


def test_prompt_is_identical_template(tmp_path):
    p = runner.render_prompt("Fix the thing.\n")
    assert "Task:\nFix the thing.\n" in p
    assert "packages/loot-core must pass" in p and "<statement.md" not in p


def test_docker_argv_isolation(tmp_path):
    a = runner.docker_argv("claude", "AP", "t01", 2, tmp_path / "task", tmp_path / "out")
    s = " ".join(a)
    assert "aa-actual:AP" in a and "--name" in a and "aa-claude-AP-t01-2" in a
    assert "CLAUDE_CONFIG_DIR=/tmp/cc" in a and "CLAUDE_CODE_OAUTH_TOKEN" in a
    assert ".claude" not in s and ":/task:ro" in s
    assert "--permission-mode bypassPermissions" in a[-1] and "--max-turns 60" in a[-1]
    c = runner.docker_argv("codex", "A", "t01", 0, tmp_path / "task", tmp_path / "out",
                           codex_auth_dir=tmp_path / "auth")
    assert f"{tmp_path / 'auth'}:/codex-auth:ro" in c and "CODEX_HOME=/tmp/codexhome" in c
    assert "--model gpt-6-luna" in c[-1] and "timeout 1500" in c[-1]
    assert c[-1].rstrip().endswith("git diff --cached HEAD > /out/diff.patch")


def test_container_script_runs_in_bash(tmp_path):
    # The quoted agent command must survive the single-quoted `bash -c`.
    import subprocess
    script = runner.container_script("codex")
    r = subprocess.run(["bash", "-n", "-c", script], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_build_queue_interleaves_conditions_deterministically():
    q = build_queue("claude", ["A", "AL", "AP", "APL"], ["t1", "t2"], 2)
    assert len(q) == 16
    assert [j.task for j in q[:8]] == ["t1"] * 4 + ["t2"] * 4
    assert all(j.pass_idx == 0 for j in q[:8]) and all(j.pass_idx == 1 for j in q[8:])
    for k in range(0, 16, 4):
        assert sorted(j.cond for j in q[k:k + 4]) == ["A", "AL", "AP", "APL"]
    assert q == build_queue("claude", ["A", "AL", "AP", "APL"], ["t1", "t2"], 2)
    orders = {tuple(j.cond for j in q[k:k + 4]) for k in range(0, 16, 4)}
    assert len(orders) > 1  # actually shuffled


def test_backoff():
    assert [backoff_s(i) for i in range(7)] == [60, 120, 240, 480, 960, 1800, 1800]


def _write_status(path: Path, status: str) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    (path / "agent.json").write_text(json.dumps({"status": status}))
    return path


def test_scheduler_skips_done_and_requeues_infra(tmp_path):
    jobs = [Job("codex", c, "t1", 0) for c in ("A", "AL", "AP")]
    done = {jobs[0]: "ok"}
    calls: list[Job] = []
    sleeps: list[float] = []
    infra_left = {jobs[1]: 2}

    def fake_run(j: Job) -> Path:
        calls.append(j)
        st = "infra" if infra_left.get(j, 0) > 0 else "timeout" if j.cond == "AP" else "ok"
        if st == "infra":
            infra_left[j] -= 1
        return _write_status(tmp_path / j.cond / str(len(calls)), st)

    res = Scheduler(jobs, workers=1, run=fake_run, sleep=sleeps.append,
                    status_of=lambda j: done.get(j), log=lambda s: None).execute()
    assert jobs[0] not in calls
    assert calls.count(jobs[1]) == 3
    assert res == {jobs[0]: "ok", jobs[1]: "ok", jobs[2]: "timeout"}
    assert len(sleeps) >= 1 and max(sleeps) <= 120


def test_scheduler_gives_up_after_max_attempts(tmp_path):
    j = Job("claude", "A", "t1", 0)
    res = Scheduler([j], workers=2, run=lambda job: _write_status(tmp_path / "x", "infra"),
                    sleep=lambda s: None, status_of=lambda job: None,
                    max_infra_attempts=3, log=lambda s: None).execute()
    assert res == {j: "infra"}
