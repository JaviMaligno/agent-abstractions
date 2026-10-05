"""`aa <subcommand>` entry point. Later tasks register more subcommands here."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

from aa import config


def _cmd_substrate_fetch(args: argparse.Namespace) -> int:
    from aa.substrate import fetch_base
    print(fetch_base())
    return 0


def _cmd_variant_build(args: argparse.Namespace) -> int:
    from aa.substrate import build_variant
    print(build_variant(args.cond))
    return 0


def _suite_tree(cond: str) -> Path:
    # Condition A runs on the base checkout itself (the lint-script patch does not
    # touch tests and base already has node_modules); other conditions run on
    # their variant tree, which must have been built and installed first.
    return config.WORK / "actual-base" if cond == "A" else config.WORK / "variants" / cond


def _cmd_suite_baseline(args: argparse.Namespace) -> int:
    from aa.suite import node_mismatch, run_suite
    tree = _suite_tree(args.cond)
    if not (tree / "node_modules").exists():
        print(f"{tree} has no node_modules; run `yarn install --immutable` there first",
              file=sys.stderr)
        return 2
    if (mm := node_mismatch(tree)) is not None:
        print(f"node {mm[1]} on PATH, but {tree} pins {mm[0]} (.nvmrc)", file=sys.stderr)
        return 2
    res = run_suite(tree, timeout=args.timeout)
    out = config.WORK / f"baseline-{args.cond}.json"
    out.write_text(json.dumps(res.to_json(), indent=2) + "\n")
    print(f"{out}: passed={len(res.passed)} failed={len(res.failed)} skipped={len(res.skipped)}")
    for t in sorted(res.failed):
        print(f"  FAILED {t}")
    return 0


# --- checker (Task 5) -------------------------------------------------------------

PROBE_SRC = config.ROOT / "substrate" / "checker" / "probe.setup.ts"
PROBE_DST = "src/mocks/aa-probe.setup.ts"
BASELINE_WRITERS = config.ROOT / "substrate" / "checker" / "baseline-writers.json"


def _cmd_checker_baseline(args: argparse.Namespace) -> int:
    """Run the full suite with the probe on every condition tree; union raw writers."""
    from aa.static_check import read_probe_events
    from aa.suite import run_suite
    writers: set[tuple[str, str]] = set()
    for cond in args.conds.split(","):
        tree = _suite_tree(cond)
        if not (tree / "node_modules").exists():
            print(f"{tree} has no node_modules; install it first", file=sys.stderr)
            return 2
        loot = tree / config.LOOT
        dst = loot / PROBE_DST
        out = config.WORK / f"probe-baseline-{cond}.jsonl"
        out.unlink(missing_ok=True)
        shutil.copy(PROBE_SRC, dst)
        old = os.environ.get("AA_PROBE_OUT")
        os.environ["AA_PROBE_OUT"] = str(out)
        try:
            res = run_suite(tree, setup_files=[Path("./" + PROBE_DST)], timeout=args.timeout)
        finally:
            dst.unlink(missing_ok=True)
            if old is None:
                os.environ.pop("AA_PROBE_OUT", None)
            else:
                os.environ["AA_PROBE_OUT"] = old
        events = [e for e in read_probe_events(out) if e.get("kind") == "raw_write"]
        writers |= {(e["caller"], e["sql"]) for e in events}
        print(f"{cond}: passed={len(res.passed)} failed={len(res.failed)} raw_writes={len(events)}")
    BASELINE_WRITERS.write_text(json.dumps(
        [{"caller": c, "sql": q} for c, q in sorted(writers)], indent=2) + "\n")
    print(f"{BASELINE_WRITERS}: {len(writers)} writers")
    return 0


# --- tasks (Task 6) ---------------------------------------------------------------

def _cmd_tasks_preview(args: argparse.Namespace) -> int:
    from aa.tasks import preview
    for reason, n in sorted(preview(since=args.since).items(), key=lambda kv: -kv[1]):
        print(f"{reason}\t{n}")
    return 0


def _cmd_tasks_mine(args: argparse.Namespace) -> int:
    from aa.tasks import filter_reason, mine
    for c in mine(since=args.since):
        print(f"{c.sha[:10]}\t{c.date}\t{filter_reason(c) or 'ok'}\t{c.subject}")
    return 0


def _cmd_tasks_materialise(args: argparse.Namespace) -> int:
    from aa.tasks import DropReason, filter_reason, materialise, mine, task_id
    cands = mine(since=args.since)
    if args.sha:
        cands = [c for c in cands if any(c.sha.startswith(s) for s in args.sha)]
    ledger_path = config.TASKS / "_ledger.json"
    ledger = json.loads(ledger_path.read_text()) if ledger_path.exists() else {}
    for c in cands:
        reason = filter_reason(c)
        if reason is None:
            res = materialise(c)
            reason = res.reason if isinstance(res, DropReason) else None
        entry = ledger.setdefault(task_id(c), {})
        entry.update({"sha": c.sha, "date": c.date, "subject": c.subject,
                      "status": "ok" if reason is None else "dropped", "reason": reason})
        print(f"{task_id(c)}\t{reason or 'ok'}")
    config.TASKS.mkdir(parents=True, exist_ok=True)
    ledger_path.write_text(json.dumps(ledger, indent=2, sort_keys=True) + "\n")
    return 0


# --- memo probe (Task 7) ----------------------------------------------------------

def _cmd_memo_estimate(args: argparse.Namespace) -> int:
    from aa.memo_probe import estimate
    from aa.tasks import load_tasks
    print(estimate(len(load_tasks(selected_only=False)), workers=args.workers))
    return 0


def _cmd_memo_run(args: argparse.Namespace) -> int:
    from aa.memo_probe import estimate, run_probe
    from aa.tasks import load_tasks
    tasks = load_tasks(selected_only=False)
    print(estimate(len(tasks), workers=args.workers))
    verdicts = run_probe(tasks, workers=args.workers)
    for tid, v in sorted(verdicts.items()):
        print(f"{tid}\t{'memorised' if v else 'clean' if v is False else 'RETRY (call failed)'}")
    return 1 if any(v is None for v in verdicts.values()) else 0


# --- docker + agents (Task 8) -----------------------------------------------------

def _cmd_image_build(args: argparse.Namespace) -> int:
    from aa.runner import build_image
    print(build_image(args.cond))
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    from aa.runner import run_all
    conds = args.conds.split(",")
    bad = [c for c in conds if c not in config.CONDITIONS]
    if bad:
        print(f"unknown condition(s): {bad}", file=sys.stderr)
        return 2
    tasks = "all" if args.tasks == "all" else args.tasks.split(",")
    results = run_all(args.agent, conds, tasks, args.passes, workers=args.workers)
    for job, status in sorted(results.items(), key=lambda kv: str(kv[0])):
        print(f"{job}\t{status}")
    return 0


def _cmd_run_one(args: argparse.Namespace) -> int:
    from aa.runner import run_one
    print(run_one(args.agent, args.cond, args.task, args.pass_idx))
    return 0


# --- viewer / status (Task 10) ----------------------------------------------------

def _cmd_view(args: argparse.Namespace) -> int:
    from aa.viewer import write_run_view
    print(write_run_view(Path(args.run_dir), tasks_dir=args.tasks_dir))
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    from aa.status import watch, write_status
    if args.watch:
        watch(config.RUNS, interval=args.interval, total_per_cell=args.total_per_cell)
    else:
        print(write_status(config.RUNS, total_per_cell=args.total_per_cell))
    return 0


# --- tables (Task 11) -------------------------------------------------------------

def _cmd_tables(args: argparse.Namespace) -> int:
    from aa.tables import build
    build(args.runs, args.out)
    print(args.out / "tables.md")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="aa")
    sub = p.add_subparsers(dest="group", required=True)

    sp = sub.add_parser("substrate", help="Actual checkout").add_subparsers(dest="cmd", required=True)
    sp.add_parser("fetch", help="clone Actual and check out BASE").set_defaults(func=_cmd_substrate_fetch)

    vp = sub.add_parser("variant", help="condition trees").add_subparsers(dest="cmd", required=True)
    vb = vp.add_parser("build", help="build work/variants/<cond>")
    vb.add_argument("cond", choices=config.CONDITIONS)
    vb.set_defaults(func=_cmd_variant_build)

    sup = sub.add_parser("suite", help="loot-core vitest suite").add_subparsers(dest="cmd", required=True)
    sb = sup.add_parser("baseline", help="run full suite, write work/baseline-<cond>.json")
    sb.add_argument("--cond", default="A", choices=config.CONDITIONS)
    sb.add_argument("--timeout", type=int, default=3600)
    sb.set_defaults(func=_cmd_suite_baseline)

    cp = sub.add_parser("checker", help="runtime probe").add_subparsers(dest="cmd", required=True)
    cb = cp.add_parser("baseline", help="write substrate/checker/baseline-writers.json")
    cb.add_argument("--conds", default=",".join(config.CONDITIONS))
    cb.add_argument("--timeout", type=int, default=3600)
    cb.set_defaults(func=_cmd_checker_baseline)

    tp = sub.add_parser("tasks", help="mine tasks from history").add_subparsers(dest="cmd", required=True)
    for name, fn, hlp in (("preview", _cmd_tasks_preview, "count candidates per drop reason"),
                          ("mine", _cmd_tasks_mine, "list candidates (needs aplus-frozen)"),
                          ("materialise", _cmd_tasks_materialise, "write tasks/<id>/ + _ledger.json")):
        t = tp.add_parser(name, help=hlp)
        t.add_argument("--since", default="2024-10-01")
        if name == "materialise":
            t.add_argument("--sha", nargs="*", default=[])
        t.set_defaults(func=fn)

    mp = sub.add_parser("memo-probe", help="memorisation probe").add_subparsers(dest="cmd", required=True)
    for name, fn in (("estimate", _cmd_memo_estimate), ("run", _cmd_memo_run)):
        m = mp.add_parser(name)
        m.add_argument("--workers", type=int, default=4)
        m.set_defaults(func=fn)

    ip = sub.add_parser("image", help="docker images").add_subparsers(dest="cmd", required=True)
    ib = ip.add_parser("build", help="build aa-actual:<cond>")
    ib.add_argument("cond", choices=config.CONDITIONS)
    ib.set_defaults(func=_cmd_image_build)

    rp = sub.add_parser("run", help="run agents (resumable)")
    rp.add_argument("--agent", required=True, choices=config.AGENTS)
    rp.add_argument("--conds", default=",".join(config.CONDITIONS))
    rp.add_argument("--tasks", default="all")
    rp.add_argument("--passes", type=int, default=config.PASSES)
    rp.add_argument("--workers", type=int, default=config.CONCURRENCY)
    rp.set_defaults(func=_cmd_run)

    r1 = sub.add_parser("run-one", help="one run, for debugging")
    r1.add_argument("--agent", required=True, choices=config.AGENTS)
    r1.add_argument("--cond", required=True, choices=config.CONDITIONS)
    r1.add_argument("--task", required=True)
    r1.add_argument("--pass", dest="pass_idx", type=int, default=0)
    r1.set_defaults(func=_cmd_run_one)

    vw = sub.add_parser("view", help="render <run_dir>/view.html")
    vw.add_argument("run_dir")
    vw.add_argument("--tasks-dir", type=Path, default=None)
    vw.set_defaults(func=_cmd_view)

    st = sub.add_parser("status", help="render runs/status.html")
    st.add_argument("--watch", action="store_true")
    st.add_argument("--interval", type=float, default=30.0)
    st.add_argument("--total-per-cell", type=int, default=None)
    st.set_defaults(func=_cmd_status)

    tb = sub.add_parser("tables", help="write out/tables.md and out/summary.json")
    tb.add_argument("--runs", type=Path, default=config.RUNS)
    tb.add_argument("--out", type=Path, default=config.ROOT / "out")
    tb.set_defaults(func=_cmd_tables)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
