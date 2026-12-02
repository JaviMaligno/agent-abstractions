"""Cost-per-task run mode (docs/specs/2026-12-01-cost-per-task-design.md).

Six agents (``config.COST_AGENTS``: haiku, claude=Sonnet, opus on Claude Code; codex=
gpt-6-luna, terra, sol on Codex) on the 15 phase-1 tasks in condition A, ``reps``
repetitions per cell. Each run reuses study 1's container runner
(:func:`aa.runner.run_one`: same image, flags, no-web, effort, parsers) with a 15-minute
wall limit, and its evaluation keeps only the clean hidden-vitest pass (no lint, no
typecheck, no violation probe): ``correct`` = status ``ok`` and report present, every
hidden file in it, >= 1 pass, 0 failures. A timeout is never correct; a timeout whose
partial diff passes is flagged ``hidden_pass_despite_timeout``.

Layout: ``runs-cost/<task>/<agent>/<rep>/`` with study 1's ``agent.json``,
``transcript.jsonl``, ``diff.patch`` and, after ``aa cost evaluate``, ``eval/`` and
``result.json``.

Resumable: a cell whose ``agent.json`` has a final status (ok / timeout / setup_error)
is skipped; ``infra`` is re-queued with backoff (and retried by the next ``aa cost run``
when it ran out of attempts). The queue is rep-major (every task x agent cell gets rep
0 before any gets rep 1), tasks interleaved across tiers and agents shuffled per task
with a fixed seed, so stopping midway leaves the cells balanced.
"""
from __future__ import annotations

import json
import os
import random
import shutil
import subprocess
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from aa import config
from aa.cost import cost_breakdown

COND = "A"
TIERS: dict[str, tuple[str, ...]] = {
    "easy": ("53dae19f70", "208283a517", "issue-1827", "issue-6738", "068185751c"),
    "medium": ("issue-4280", "issue-8856", "81ea158cf6", "93508bc6a3", "issue-1331"),
    "hard": ("35e04473aa", "issue-5012", "issue-3218", "issue-8855", "df4dc0d6cc"),
}
TASK_TIER = {t: tier for tier, ts in TIERS.items() for t in ts}
ALL_TASKS = tuple(t for ts in TIERS.values() for t in ts)
WALL_LIMIT_S = 15 * 60
CONCURRENCY = 2  # the Docker VM has ~6 GB; every container asks for 6g
SEED = 20261201
RUNS = config.ROOT / os.environ.get("AA_COST_RUNS_DIR", "runs-cost")
NAME_PREFIX = "aa-cost"


def resolve_tasks(spec: str | Iterable[str]) -> list[str]:
    """'all', tier names and/or task ids (comma list or iterable) -> task ids in the
    tier-interleaved order; ValueError for anything unknown."""
    items = [s for s in (spec.split(",") if isinstance(spec, str) else spec) if s]
    chosen: set[str] = set()
    for it in items:
        if it == "all":
            chosen |= set(ALL_TASKS)
        elif it in TIERS:
            chosen |= set(TIERS[it])
        elif it in TASK_TIER:
            chosen.add(it)
        else:
            raise ValueError(f"unknown task or tier {it!r}")
    return [t for t in interleaved_tasks() if t in chosen]


def interleaved_tasks() -> list[str]:
    """easy[0], medium[0], hard[0], easy[1], ...: every prefix covers the tiers evenly."""
    cols = list(TIERS.values())
    return [c[i] for i in range(max(len(c) for c in cols)) for c in cols if i < len(c)]


def resolve_agents(spec: str | Iterable[str]) -> list[str]:
    items = [s for s in (spec.split(",") if isinstance(spec, str) else spec) if s]
    if items == ["all"]:
        return list(config.COST_AGENTS)
    bad = [a for a in items if a not in config.COST_AGENTS]
    if bad:
        raise ValueError(f"unknown agent(s) {bad}; choose from {config.COST_AGENTS}")
    return items


def run_dir(task: str, agent: str, rep: int, root: Path | None = None) -> Path:
    return (root or RUNS) / task / agent / str(rep)


def build_queue(agents: Iterable[str], tasks: Iterable[str], reps: int,
                seed: int = SEED, cond: str = COND) -> list[Any]:
    """Rep-major queue of :class:`aa.runner.Job` (``cond``: A, or R for the hard arm;
    ``pass_idx`` = rep): for rep, for task (as given), agents shuffled with a fixed seed."""
    from aa.runner import Job
    agents, tasks = list(agents), list(tasks)
    rng = random.Random(seed)
    q = []
    for rep in range(reps):
        for t in tasks:
            order = agents[:]
            rng.shuffle(order)
            q += [Job(a, cond, t, rep) for a in order]
    return q


def run_job(job: Any, root: Path | None = None, wall_limit_s: int = WALL_LIMIT_S) -> Path:
    from aa.runner import run_one
    return run_one(job.agent, COND, job.task, job.pass_idx, wall_limit_s=wall_limit_s,
                   out_dir=run_dir(job.task, job.agent, job.pass_idx, root),
                   name_prefix=NAME_PREFIX,
                   extra={"mode": "cost", "rep": job.pass_idx, "tier": TASK_TIER.get(job.task),
                          "effort": config.EFFORT, "wall_limit_s": wall_limit_s})


def make_scheduler(agents: Iterable[str], tasks: Iterable[str], reps: int, *,
                   workers: int = CONCURRENCY, root: Path | None = None,
                   wall_limit_s: int = WALL_LIMIT_S,
                   run: Callable[[Any], Path] | None = None,
                   log: Callable[[str], None] = print, cond: str = COND) -> Any:
    """Study 1's :class:`aa.runner.Scheduler` over the cost queue and layout (the hard
    arm, :mod:`aa.cost_hard`, passes its own ``run``, ``root`` and ``cond``)."""
    from aa.runner import Scheduler, read_status
    root = root or RUNS
    return Scheduler(
        build_queue(agents, tasks, reps, cond=cond), workers=workers,
        run=run or (lambda j: run_job(j, root, wall_limit_s)),
        status_of=lambda j: read_status(run_dir(j.task, j.agent, j.pass_idx, root)),
        log=log)


def run_all(agents: Iterable[str], tasks: Iterable[str], reps: int, **kw: Any) -> dict:
    return make_scheduler(agents, tasks, reps, **kw).execute()


# --------------------------------------------------------------------------- evaluate

EVAL_DIR = "eval"
RESULT = "result.json"


def _read_json(p: Path) -> dict | None:
    try:
        d = json.loads(p.read_text())
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def result_status(agent_status: str | None) -> str:
    """ok / timeout stay; infra_exhausted -> infra; setup_error / harness_error kept."""
    if agent_status == "infra_exhausted":
        return "infra"
    return str(agent_status)


def assemble_result(meta: dict, hidden: dict | None, eval_error: str | None, *,
                    tier: str | None = None, arm: str = "phase1") -> dict:
    """Pure: result.json from agent.json, the clean-pass outcome and the eval error.
    ``tier``: default the phase-1 tier of the task; ``arm``: phase1 or hard."""
    from aa.evaluate import EVALUATED
    usage = meta.get("usage") or {}
    agent, task = meta.get("agent"), meta.get("task")
    model = meta.get("model") or config.MODELS.get(str(agent))
    status = result_status(meta.get("status"))
    try:
        b = cost_breakdown(model, usage) if model else None
    except ValueError:
        b = None
    missing = usage.get("input_tokens") is None or usage.get("output_tokens") is None

    def tok(k: str) -> int | None:
        v = usage.get(k)
        return None if v is None else int(v)

    evaluated = meta.get("status") in EVALUATED
    hidden_pass = bool(evaluated and hidden and hidden.get("correct") and eval_error is None)
    return {
        "task": task, "tier": tier or TASK_TIER.get(str(task)), "arm": arm,
        "agent": agent, "model": model,
        "engine": config.ENGINE.get(str(agent)), "rep": meta.get("pass"),
        "status": status, "status_detail": meta.get("status"),
        # a timeout (wall limit or Claude's turn limit) is a failed attempt even when its
        # partial diff passes the hidden tests; that outcome is kept apart
        "correct": hidden_pass and meta.get("status") == "ok",
        "hidden_pass_despite_timeout": hidden_pass and meta.get("status") == "timeout",
        "hidden": hidden, "eval_error": eval_error if evaluated else "not_evaluated",
        "tokens": {"input": tok("input_tokens"), "cached_input": tok("cached_input_tokens"),
                   "output": tok("output_tokens"), "fresh_input": tok("fresh_input_tokens"),
                   "cache_write": tok("cache_write_tokens"),
                   "cache_write_5m": tok("cache_write_5m_tokens"),
                   "cache_write_1h": tok("cache_write_1h_tokens"),
                   "cache_read": tok("cache_read_tokens"),
                   "reasoning_output": tok("reasoning_output_tokens")},
        "usage_missing": missing,
        "turns": int(usage.get("turns") or 0), "tool_calls": int(usage.get("tool_calls") or 0),
        "wall_s": meta.get("wall_s"),
        "cost_usd": None if b is None else round(b["cost_usd"], 8),
        "cost_by_kind": None if b is None else {k: round(v, 8) for k, v in b["by_kind"].items()},
        "cost_basis": None if b is None else b["basis"],
        "cost_main_model_usd": None if b is None else round(b["main_model_cost_usd"], 8),
        "cost_other_models_usd": None if b is None else round(b["other_models_cost_usd"], 8),
        "cost_by_model": None if b is None else {
            m: round(v["cost_usd"], 8) for m, v in b["by_model"].items()},
        "unpriced_models": None if b is None else b["unpriced_models"],
        "long_context_basis": None if b is None else b["long_context_basis"],
        "cli_cost_usd": usage.get("cli_cost_usd"),
        "usage": usage,
        "cli_version": meta.get("cli_version"), "effort": meta.get("effort"),
        "contamination_flag": bool(meta.get("contamination_flag")),
        "contamination_hits": meta.get("contamination_hits") or [],
    }


def evaluate_run(rd: Path, *, tasks_root: Path | None = None,
                 execute: Callable[[list[str], int], int] | None = None,
                 checker_dir: Path | None = None) -> dict | None:
    """Evaluate one cost run dir -> ``result.json``; None if the run is not final."""
    from aa import evaluate as ev
    rd = Path(rd).resolve()
    meta = _read_json(rd / "agent.json")
    if meta is None or meta.get("status") == "infra":
        return None
    execute = execute or ev.docker_execute
    checker_dir = checker_dir or ev.PROBE_SRC.parent
    hidden: dict | None = None
    eval_error: str | None = None
    if meta.get("status") in ev.EVALUATED:
        eval_dir = rd / EVAL_DIR
        try:
            task, task_dir = ev.load_task_meta(meta["task"], tasks_root)
            revert = task["per_condition"][COND]["revert_patch"]
            if not task.get("hidden_tests"):
                raise ValueError("task has no hidden_tests")
            if eval_dir.exists():
                shutil.rmtree(eval_dir)
            eval_dir.mkdir()
            ev.stage_hidden_tests(task_dir, task["hidden_tests"], COND, eval_dir)
            new_hidden = task["hidden_tests"] if task.get("kind") == "issue" else []
            script = ev.eval_script(revert, task["hidden_tests"], new_hidden=new_hidden,
                                    static_checks=False, probe=False)
            argv = ev.eval_docker_argv(COND, rd, task_dir.resolve(), eval_dir, script,
                                       checker_dir)
        except (OSError, KeyError, ValueError) as exc:
            eval_error = f"setup:{type(exc).__name__}: {exc}"[:300]
        else:
            try:
                execute(argv, ev.STEP_TIMEOUT_S + 300)
            except subprocess.TimeoutExpired:
                eval_error = "eval_timeout"
            except Exception:  # noqa: BLE001 - docker missing: recorded as `container`
                pass
            if eval_error is None:
                e = ev._read_text(eval_dir / "eval_error").strip()
                eval_error = e or (None if (eval_dir / "eval_done").exists() else "container")
            if eval_error is None:
                report = _read_json(eval_dir / "report.json")
                hidden = ev.hidden_outcome(report, task["hidden_tests"])
    result = assemble_result(meta, hidden, eval_error)
    ev._write_json(rd / RESULT, result)
    return result


def pending_runs(root: Path | None = None, force: bool = False) -> list[Path]:
    out = []
    for meta_p in sorted(Path(root or RUNS).glob("*/*/*/agent.json")):
        meta = _read_json(meta_p)
        if meta is None or meta.get("status") in ("infra", None):
            continue
        if force or not (meta_p.parent / RESULT).exists():
            out.append(meta_p.parent)
    return out


def evaluate_all(root: Path | None = None, *, force: bool = False, workers: int = CONCURRENCY,
                 log: Callable[[str], None] = print,
                 evaluate: Callable[..., dict | None] | None = None,
                 **kw: Any) -> dict[Path, dict | None]:
    """Evaluate every pending run under ``root`` with ``evaluate`` (default
    :func:`evaluate_run`; the hard arm passes :func:`aa.cost_hard.evaluate_run`)."""
    results: dict[Path, dict | None] = {}
    evaluate = evaluate or evaluate_run

    def one(d: Path) -> None:
        try:
            r = evaluate(d, **kw)
        except Exception as exc:  # noqa: BLE001 - one run never stops the batch
            log(f"{d}: evaluator crashed: {type(exc).__name__}: {exc}")
            r = None
        results[d] = r
        if r is not None:
            log(f"{d}: status={r['status']} correct={r['correct']} "
                f"cost_usd={r['cost_usd']} eval_error={r['eval_error']}")

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        list(pool.map(one, pending_runs(root, force)))
    return results
