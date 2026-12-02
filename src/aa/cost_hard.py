"""Cost-per-task study, hard arm (spec amendment 2026-12-02).

The phase-1 pilot (15 tasks, ``aa.cost_run``) never had the big model cheaper per
solved task: the small models solved most tasks. The hard arm aims at the tasks where
small models collapse: four study-2 chain steps (``STEPS``), each run as a
**standalone** task in condition R (image ``aa-actual:R``).

Starting tree: the R variant plus the reference patches (``reference.R.patch``) of every
earlier step of the same zone, applied in chain order. Every run of a step starts from
the same correct tree, whatever any agent did. The tree is built by the chain runner's
own container script (:func:`aa.chain_runner.chain_container_script`, via
:func:`aa.chain_runner.docker_launcher`): the reference patches arrive as the start
bundle on stdin exactly as a chain's carried diffs would (``patches/NN-T<i>.patch``),
the start tree is committed into a fresh repository and diff / tree dumps are the chain
runner's.

Prompt: the one the chain runner gives that step in condition R
(``runner.render_prompt(step.statement())`` over :func:`aa.chains.load_arm_chain`).

Correctness: the check the chain evaluator applies to that step
(:func:`aa.chain_eval.step_outcome` on one clean, seeded vitest pass over the hidden
tests of steps 1..k, test infra restored from the image): every hidden file of step k
in the report, >= 1 pass, no failure, every ``consumers.json`` test passing. No lint,
typecheck, duplication or ratchet. A timeout is never correct (as in the cost mode);
the earlier steps' tests are run too (as in the chain evaluator) and reported as
``carried_detail``, not counted in ``correct``.

Start-tree enforcement: the first run of a step that records a start tree pins it in
``runs-cost-hard/<step>/expected_start_tree`` (atomic, first writer wins); every later
run of that step whose start tree differs is a ``setup_error`` (as the chain runner
treats a carry mismatch), so the image changing between runs cannot give one step two
starting points. At evaluation, a run whose start tree differs from the one the
evaluator rebuilt (``tree_check.start`` False: the image changed between the run and its
evaluation) gets ``eval_error = "start_tree_mismatch"`` and ``correct = None``; the
summary leaves it out of the cost tables and warns. The image digest at evaluation is
recorded next to the run's (``eval_image_digest`` / ``image_digest``).

Layout ``runs-cost-hard/<step>/<agent>/<rep>/`` with the cost mode's ``agent.json``,
``transcript.jsonl``, ``diff.patch`` and, after evaluation, ``eval/`` and
``result.json`` (the cost mode's schema; ``task`` = ``Z2-T3``, ``tier`` = ``hard``,
``arm`` = ``hard``). Same six agents, same rep-major interleaved resumable queue
(:func:`aa.cost_run.make_scheduler`), wall limit 25 min.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
from collections.abc import Callable, Iterable
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from aa import config

ARM = "hard"
COND = "R"
TIER = "hard"
# zone-interleaved: every prefix of the queue covers both zones
STEPS: tuple[str, ...] = ("Z2-T3", "Z4-T1", "Z2-T4", "Z4-T3")
WALL_LIMIT_S = 25 * 60
RUNS = config.ROOT / os.environ.get("AA_COST_HARD_RUNS_DIR", "runs-cost-hard")
OUT = config.ROOT / "out" / "cost-hard"
NAME_PREFIX = "aa-cost-hard"
REFERENCE = f"reference.{COND}.patch"
PIN = "expected_start_tree"  # runs-cost-hard/<step>/expected_start_tree
START_TREE_MISMATCH = "start_tree_mismatch"
_STEP_ID = re.compile(r"^(Z\d+)-(T\d+)$")


def split_step(task: str) -> tuple[str, str]:
    """'Z2-T3' -> ('Z2', 'T3'); ValueError otherwise."""
    m = _STEP_ID.match(str(task))
    if not m:
        raise ValueError(f"not a chain step id {task!r} (expected e.g. 'Z2-T3')")
    return m.group(1), m.group(2)


def resolve_steps(spec: str | Iterable[str]) -> list[str]:
    """'all' / 'hard' and/or step ids -> step ids in ``STEPS`` order."""
    items = [s for s in (spec.split(",") if isinstance(spec, str) else spec) if s]
    chosen: set[str] = set()
    for it in items:
        if it in ("all", TIER):
            chosen |= set(STEPS)
        elif it in STEPS:
            chosen.add(it)
        else:
            raise ValueError(f"unknown hard-arm step {it!r}; choose from {', '.join(STEPS)}")
    return [s for s in STEPS if s in chosen]


def _chain(zone: str, tasks_root: Path | None = None):
    from aa.chains import load_arm_chain
    return load_arm_chain(zone, COND, tasks_root)


def _position(task: str, tasks_root: Path | None = None) -> tuple[Any, int]:
    zone, sid = split_step(task)
    chain = _chain(zone, tasks_root)
    if sid not in chain.step_ids:
        raise ValueError(f"{zone} has no step {sid}")
    return chain, chain.step_ids.index(sid)


def reference_patches(task: str, tasks_root: Path | None = None) -> list[Path]:
    """The reference patches the step's start tree is built from: ``reference.R.patch``
    of every earlier step of the zone, in chain order (empty for a zone's T1)."""
    chain, k = _position(task, tasks_root)
    out = []
    for s in chain.steps[:k]:
        p = chain.root / s.id / REFERENCE
        if not p.is_file() or not p.read_text().strip():
            raise ValueError(f"{p} missing or empty")
        out.append(p)
    return out


def step_prompt(task: str, tasks_root: Path | None = None) -> str:
    """The chain runner's prompt for that step in condition R."""
    from aa import runner
    chain, k = _position(task, tasks_root)
    return runner.render_prompt(chain.steps[k].statement())


def write_start_bundle(task: str, dest: Path, tasks_root: Path | None = None) -> dict:
    """The start bundle the chain container script reads on stdin (the chain runner's
    format, :func:`aa.chain_runner.write_bundle`): ``patches/NN-T<i>.patch`` = the
    reference patches in chain order. Returns the start plan recorded in agent.json."""
    patches = reference_patches(task, tasks_root)
    names = []
    with tarfile.open(dest, "w") as tar:
        for i, p in enumerate(patches, start=1):
            name = f"{i:02d}-{p.parent.name}.patch"
            tar.add(p, arcname=f"patches/{name}")
            names.append(name)
    return {"from": "image", "reference": REFERENCE,
            "patches": [f"{p.parent.parent.name}/{p.parent.name}/{p.name}" for p in patches],
            "bundle_names": names,
            "sha256": [hashlib.sha256(p.read_bytes()).hexdigest() for p in patches]}


def run_dir(task: str, agent: str, rep: int, root: Path | None = None) -> Path:
    return (root or RUNS) / task / agent / str(rep)


def container_name(task: str, agent: str, rep: int, root: Path | None = None) -> str:
    from aa.chain_runner import root_tag
    return f"{NAME_PREFIX}-{root_tag(root or RUNS)}-{agent}-{task}-{rep}".lower()


def pin_path(task: str, root: Path | None = None) -> Path:
    return (root or RUNS) / task / PIN


def pinned_start_tree(task: str, root: Path | None = None) -> str | None:
    """The step's pinned start tree, None when no run has recorded one yet."""
    return _read_text(pin_path(task, root)) or None


def pin_start_tree(task: str, tree: str, root: Path | None = None) -> str:
    """Pin ``tree`` as the step's start tree unless one is pinned already (atomic: a
    hard link either creates the pin or fails, so concurrent first runs agree); returns
    the pinned tree, which every run of the step must match."""
    path = pin_path(task, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{PIN}-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(tree + "\n")
        try:
            os.link(tmp, path)
        except FileExistsError:
            pass
    finally:
        os.unlink(tmp)
    return pinned_start_tree(task, root) or tree


# --------------------------------------------------------------------------- run

def run_one(agent: str, task: str, rep: int, *, root: Path | None = None,
            wall_limit_s: int = WALL_LIMIT_S, tasks_root: Path | None = None,
            launcher: Callable | None = None, executor: Callable | None = None) -> Path:
    """Run one agent on one hard-arm step; returns the run dir (always has agent.json).
    ``launcher`` / ``executor``: :mod:`aa.chain_runner`'s (injectable for tests)."""
    from aa import runner
    out = run_dir(task, agent, rep, root)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    cli_version, cli_source = runner.recorded_cli_version(agent, COND)
    zone, sid = split_step(task)
    base = {"agent": agent, "cond": COND, "task": task, "pass": rep,
            "model": config.MODELS.get(agent), "cli_version": cli_version,
            "cli_version_source": cli_source,
            "mode": "cost", "arm": ARM, "rep": rep, "tier": TIER, "zone": zone, "step": sid,
            "effort": config.EFFORT, "wall_limit_s": wall_limit_s,
            "turn_limit": config.TURN_LIMIT}
    try:
        return _run_one(agent, task, rep, out, base, root, wall_limit_s, tasks_root,
                        launcher, executor)
    except Exception as e:  # noqa: BLE001 - recorded so the run is never silently lost
        runner._write_agent_json(out, base | {"status": "harness_error",
                                              "error": f"{type(e).__name__}: {e}"})
        return out


def _read_text(p: Path) -> str | None:
    return p.read_text().strip() if p.exists() else None


def _run_one(agent: str, task: str, rep: int, out: Path, base: dict, root: Path | None,
             wall_limit_s: int, tasks_root: Path | None, launcher: Callable | None,
             executor: Callable | None) -> Path:
    from aa import chain_runner as cr
    from aa import runner
    from aa.agents import detect_contamination, parse_stream, transport_stalled
    launcher = launcher or cr.docker_launcher
    executor = executor or cr.subprocess_executor
    turn_limit = config.TURN_LIMIT
    name = container_name(task, agent, rep, root)
    with tempfile.TemporaryDirectory(prefix="aa-cost-hard-") as tmp:
        tmp = Path(tmp)
        prompt_file = tmp / "prompt.txt"
        prompt_file.write_text(step_prompt(task, tasks_root))
        bundle = tmp / "start.tar"
        plan = write_start_bundle(task, bundle, tasks_root)
        (out / "start.json").write_text(json.dumps(plan, indent=2) + "\n")
        argv, env = launcher(agent, COND, name, prompt_file, out, tmp, wall_limit_s, turn_limit)
        started = datetime.now(timezone.utc)
        t0 = time.monotonic()
        docker_rc, docker_err = executor(argv, env, bundle, wall_limit_s + cr.HOST_GRACE_S,
                                         name)
        wall_s = round(time.monotonic() - t0, 1)
    exit_s = _read_text(out / "exit_code")
    exit_code = int(exit_s) if exit_s else None
    transcript = out / "transcript.jsonl"
    lines = transcript.read_text(errors="replace").splitlines() if transcript.exists() else []
    usage, outcome = parse_stream(agent, lines)
    status = runner.classify_setup((out / "setup_ok").exists(), docker_rc) \
        or runner.classify_status(outcome, exit_code, usage, turn_limit,
                                  stalled=transport_stalled(agent, lines))
    start_tree = _read_text(out / "start_tree") or None
    expected = pin_start_tree(task, start_tree, root) if start_tree else \
        pinned_start_tree(task, root)
    exact = None if not (start_tree and expected) else start_tree == expected
    error = ""
    if exact is False:
        # every run of a step must start from the same tree (the chain runner's rule
        # for a carry mismatch): the image changed since the step's tree was pinned
        status = "setup_error"
        error = (f"{START_TREE_MISMATCH}: start_tree {start_tree} != pinned {expected} "
                 f"({pin_path(task, root)})")
    hits = detect_contamination(agent, lines, ())
    runner._write_agent_json(out, base | {
        "status": status, "outcome": outcome, "exit_code": exit_code, "docker_rc": docker_rc,
        "docker_stderr": docker_err if status in ("infra", "setup_error") else "",
        "error": error,
        "usage": asdict(usage), "wall_s": wall_s, "started_at": started.isoformat(),
        "image_digest": runner.image_digest(runner.image_tag(COND)),
        "start": plan | {"start_tree": start_tree, "expected_start_tree": expected,
                         "exact": exact},
        "post_tree": _read_text(out / "post_tree"),
        "diff_ok": (out / "diff_ok").exists(), "tree_fallback": (out / "tree.tar").exists(),
        "model_reported": cr.reported_models(lines),
        "cli_version_reported": _read_text(out / "cli_version") or None,
        "contamination_flag": bool(hits), "contamination_hits": hits,
    })
    return out


def run_job(job: Any, root: Path | None = None, wall_limit_s: int = WALL_LIMIT_S) -> Path:
    return run_one(job.agent, job.task, job.pass_idx, root=root, wall_limit_s=wall_limit_s)


def make_scheduler(agents: Iterable[str], steps: Iterable[str], reps: int, *,
                   root: Path | None = None, wall_limit_s: int = WALL_LIMIT_S,
                   run: Callable[[Any], Path] | None = None, **kw: Any) -> Any:
    """The cost mode's scheduler (rep-major, agents shuffled per step, resumable) over
    the hard arm's steps, condition R and layout."""
    from aa import cost_run
    root = root or RUNS
    return cost_run.make_scheduler(
        agents, steps, reps, root=root, cond=COND,
        run=run or (lambda j: run_job(j, root, wall_limit_s)), **kw)


def run_all(agents: Iterable[str], steps: Iterable[str], reps: int, **kw: Any) -> dict:
    return make_scheduler(agents, steps, reps, **kw).execute()


# --------------------------------------------------------------------------- evaluate

def eval_script(plan_patches: list[str], hidden_tests: list[str], *, agent_tree: str) -> str:
    """The chain evaluator's script for the step (:func:`aa.chain_eval.chain_eval_script`)
    with the reference patches as the carry plan and no static checks or duplication:
    rebuild start tree, apply the agent's diff (or tree.tar), restore test infra, stage
    the hidden tests of steps 1..k, one seeded clean vitest pass."""
    from aa import chain_eval as ce
    return ce.chain_eval_script("run", {"from": "image", "patches": plan_patches},
                                agent_tree=agent_tree, hidden_tests=hidden_tests,
                                zone_files=[], zone_dirs=[], static_checks=False,
                                duplication=False, case_sensitive_git=True)


def eval_docker_argv(rd: Path, eval_dir: Path, script: str, checker_dir: Path) -> list[str]:
    """Network off; the run dir read-only at /chain/run (its diff.patch / tree.tar and
    the staged reference patches under eval/start/), /out = eval dir."""
    from aa.chain_runner import root_tag
    parts = Path(rd).parts[-3:]
    name = f"aa-eval-cost-hard-{root_tag(Path(rd).parents[2])}-" + "-".join(parts)
    return ["docker", "run", "--rm", "--name", re.sub(r"[^\w.-]", "_", name),
            "--network", "none", "--cpus", "2", "--memory", "6g",
            "-v", f"{rd}:/chain/run:ro", "-v", f"{checker_dir}:/checker:ro",
            "-v", f"{eval_dir}:/out", f"aa-actual:{COND}", "bash", "-c", script]


def step_hidden_outcome(report: dict | None, chain: Any, step: Any,
                        eval_error: str | None) -> dict:
    """The chain evaluator's verdict on step k (``correct`` as
    :func:`aa.chain_eval.assemble_step_result` sets it) plus the earlier steps' tests on
    this tree (``carried_detail``, informational)."""
    from aa import chain_eval as ce
    own = ce.step_outcome(report, step)
    carried = {}
    for prev in chain.steps[:step.index - 1]:
        o = ce.step_outcome(report, prev, chain.superseded(step, prev))
        carried[prev.id] = {"correct": o["correct"],
                            "failed_tests": sum(not v for v in o["tests"].values())}
    return {"correct": own["correct"] and eval_error is None,
            "passed": own["passed"], "failed": own["failed"],
            "failed_tests": own["failed_tests"], "missing_files": own["missing_files"],
            "consumers": own["consumers"], "consumers_passed": own["consumers_passed"],
            "consumers_total": own["consumers_total"], "tests": own["tests"],
            "carried_detail": carried}


def evaluate_run(rd: Path, *, tasks_root: Path | None = None,
                 execute: Callable[[list[str], int], int] | None = None,
                 checker_dir: Path | None = None) -> dict | None:
    """Evaluate one hard-arm run dir -> ``result.json``; None if the run is not final."""
    from aa import chain_eval as ce
    from aa import cost_run
    from aa import evaluate as ev
    from aa import runner
    rd = Path(rd).resolve()
    meta = cost_run._read_json(rd / "agent.json")
    if meta is None or meta.get("status") == "infra":
        return None
    execute = execute or ev.docker_execute
    checker_dir = checker_dir or ce.SEED_SRC.parent
    hidden: dict | None = None
    eval_error: str | None = None
    tree_check = None
    if meta.get("status") in ev.EVALUATED:
        eval_dir = rd / cost_run.EVAL_DIR
        try:
            zone, sid = split_step(meta["task"])
            chain = ce.load_chain(zone, tasks_root)
            step = chain.step(sid)
            if eval_dir.exists():
                shutil.rmtree(eval_dir)
            (eval_dir / "start").mkdir(parents=True)
            plan = []
            for i, p in enumerate(reference_patches(meta["task"], tasks_root), start=1):
                name = f"{i:02d}-{p.parent.name}.patch"
                shutil.copy(p, eval_dir / "start" / name)
                plan.append(f"run/{cost_run.EVAL_DIR}/start/{name}")
            every_hidden: list[str] = []
            for s in chain.steps[:step.index]:
                every_hidden += ev.stage_hidden_tests(s.dir, s.hidden, COND, eval_dir)
            tar = not (rd / "diff_ok").exists() and (rd / "tree.tar").exists()
            script = eval_script(plan, every_hidden, agent_tree="tar" if tar else "diff")
            argv = eval_docker_argv(rd, eval_dir, script, checker_dir)
        except (OSError, KeyError, ValueError) as exc:
            eval_error = f"setup:{type(exc).__name__}: {exc}"[:300]
        else:
            try:
                execute(argv, ce.HOST_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                eval_error = "eval_timeout"
            except Exception:  # noqa: BLE001 - docker missing: recorded as `container`
                pass
            if eval_error is None:
                e = ev._read_text(eval_dir / "eval_error").strip()
                eval_error = e or (None if (eval_dir / "eval_done").exists() else "container")
            runner_trees = {"start": _read_text(rd / "start_tree"),
                            "post": _read_text(rd / "post_tree")}
            mine = {k: ev._read_text(eval_dir / f"{k}_tree").strip() or None
                    for k in ("start", "post")}
            tree_check = {k: None if not (runner_trees[k] and mine[k])
                          else runner_trees[k] == mine[k] for k in ("start", "post")}
            if eval_error not in ce.EVAL_ERRORS_NOTHING_RAN:
                report = cost_run._read_json(eval_dir / "report.json")
                if report is not None or eval_error is None:
                    hidden = step_hidden_outcome(report, chain, step, eval_error)
            if tree_check["start"] is False and eval_error is None:
                # the evaluator rebuilt another base than the one the agent worked on
                # (image changed since the run): its diff cannot be judged here
                eval_error = START_TREE_MISMATCH
    result = cost_run.assemble_result(meta, hidden, eval_error, tier=TIER, arm=ARM)
    if eval_error == START_TREE_MISMATCH:
        result["correct"] = None
    result.update({"cond": COND, "zone": meta.get("zone"), "step": meta.get("step"),
                   "start_tree": (meta.get("start") or {}).get("start_tree")
                   or _read_text(rd / "start_tree"),
                   "tree_check": tree_check,
                   "image_digest": meta.get("image_digest"),
                   "eval_image_digest": runner.image_digest(runner.image_tag(COND))})
    ev._write_json(rd / cost_run.RESULT, result)
    return result


def evaluate_all(root: Path | None = None, **kw: Any) -> dict[Path, dict | None]:
    from aa import cost_run
    return cost_run.evaluate_all(root or RUNS, evaluate=evaluate_run, **kw)


def start_tree_consistency(root: Path | None = None) -> dict[str, list[str]]:
    """Step -> the distinct start trees its runs recorded: more than one means the runs
    did not all start from the same tree (a harness defect)."""
    out: dict[str, set[str]] = {}
    for p in sorted(Path(root or RUNS).glob("*/*/*/start_tree")):
        t = p.read_text().strip()
        if t:
            out.setdefault(p.parents[2].name, set()).add(t)
    return {k: sorted(v) for k, v in out.items()}

