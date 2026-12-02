"""`aa cost summary`: cost per solved task by tier and agent (cost-per-task study).

Reads ``runs-cost/<task>/<agent>/<rep>/result.json`` (``aa.cost_run``) and writes
``out/cost/summary.json`` and ``summary.md``; the hard arm (``aa.cost_hard``) reads
``runs-cost-hard/`` and writes ``out/cost-hard/``; ``--arm both`` pools the two run
trees into one report (``out/cost-combined/``). The hard arm's steps are their own tier
(``hard-arm``, apart from phase 1's ``hard`` tier, although their result.json says
``tier: hard``): tiers are never merged, only ``all`` pools them. Pair bootstraps
resample tasks within a tier, i.e. chain steps in the hard arm.

Definitions (per tier x agent; ``all`` pools the tiers):

- runs counted: status ``ok`` or ``timeout`` (a timeout is a failed attempt whose
  tokens were spent). ``infra`` / ``setup_error`` runs are left out: they are not the
  agent's attempts.
- cost of a run: list-price USD recomputed from the stored usage with the current
  ``data/prices.json`` (:func:`aa.cost.cost_breakdown`), so a price correction needs no
  re-evaluation. Claude runs include subagent and helper calls (every model in
  ``modelUsage``); ``mean_other_model_cost`` is the part spent on models other than the
  agent's own.
- runs without usage (a Codex run killed at the wall limit before ``turn.completed``)
  are never given $0: their cost is imputed as the mean cost of the same cell's
  timeouts that do have usage (``impute_basis`` ``timeout_mean``), else the cell's
  highest observed run cost (``cell_max``); a run that cannot be imputed is left out of
  cost and attempts alike. ``n_cost_missing`` / ``n_cost_imputed`` count them, every
  cost figure is also given without imputation (``*_observed``: such runs left out of
  both the numerator and the attempts), and summary.md flags those cells.
- success rate: solved / runs (Wilson 95 % interval). Only status ``ok`` can be solved.
- cost per solved task: total cost / solved runs (pooled).
- cost-of-pass: per task, mean cost per run / success rate on that task. ``cost_of_pass``
  is the mean over the cell's tasks, infinite when any task was never solved
  (``unsolved_tasks``); ``cost_of_pass_solved_tasks`` is the mean over the tasks solved
  at least once only, which is NOT comparable across agents (a weaker model averages
  over easier tasks). Pair comparisons give cost-of-pass on the tasks both models
  solved at least once (``cop_common``).
- pair comparisons (within a CLI family, smaller vs bigger model): ratio of cost per
  solved task (big / small) and difference in success rate, with percentile bootstrap
  intervals that resample tasks (with all their runs) within the tier. Draws where the
  ratio is undefined (neither model solves the resampled tasks) are counted
  (``*_n_undefined``, with ``*_n_inf`` for draws where only the small model solves);
  the interval is computed without the undefined ones and marked ``*_ci_unreliable``
  when they exceed 5 % of the draws.
- escalation (simulated from real runs): run the small model; when it fails, run the
  big one (rep i of the small model is paired with rep i of the big one on the same
  task, cycling if the big one has fewer reps). Cost = small + big on failures; a
  trajectory with a run whose cost is unknown (and not imputable) is left out.
- price sensitivity: cost is linear in the price table, so the big model's cost per
  solved task at a price multiplier s is s x its cost at list price; ``break_even_scale``
  is the multiplier at which the big model costs the same per solved task as the small one.
"""
from __future__ import annotations

import json
import math
import random
from collections import defaultdict
from collections.abc import Iterable
from itertools import combinations
from pathlib import Path
from statistics import median
from typing import Any

from aa import config
from aa.cost import cost_breakdown, load_prices
from aa.cost_hard import ARM as HARD_ARM
from aa.cost_hard import START_TREE_MISMATCH
from aa.cost_hard import STEPS as HARD_STEPS
from aa.cost_run import RUNS, TASK_TIER, TIERS
from aa.stats import wilson

COUNTED = ("ok", "timeout")
# eval errors that void a run (left out of every table): the hard arm's run whose start
# tree is not the one the evaluator rebuilt (aa.cost_hard.evaluate_run)
VOIDED_EVAL_ERRORS = (START_TREE_MISMATCH,)
FAMILIES = {"claude": ("haiku", "claude", "opus"), "codex": ("codex", "terra", "sol")}
HARD_ARM_TIER = "hard-arm"  # summary label of the hard arm's steps (result.json: hard)
TIER_ORDER = (*TIERS, HARD_ARM_TIER, "all")
SCALES = (0.25, 0.5, 1.0, 2.0, 4.0)
TOKEN_KINDS = ("fresh_input", "cache_write", "cache_read", "output", "reasoning_output")
BOOTSTRAP = 2000
BOOT_SEED = 20261201
UNDEFINED_MAX = 0.05  # share of undefined bootstrap draws above which a CI is flagged


def pairs() -> list[tuple[str, str]]:
    """(small, big) pairs within each family, in price order."""
    return [p for fam in FAMILIES.values() for p in combinations(fam, 2)]


# --------------------------------------------------------------------------- loading

def tier_of(r: dict) -> str | None:
    """Summary tier of a result: the hard arm's steps are ``hard-arm`` (never merged
    with phase 1's ``hard`` tier); phase-1 runs keep their tier."""
    if r.get("arm") == HARD_ARM or str(r.get("task")) in HARD_STEPS:
        return HARD_ARM_TIER
    return r.get("tier") or TASK_TIER.get(str(r.get("task")))


def load_results(root: Path | Iterable[Path] | None = None) -> list[dict]:
    """Every result.json under one runs root or several (``--arm both``)."""
    roots = [Path(root or RUNS)] if root is None or isinstance(root, (str, Path)) \
        else [Path(r) for r in root]
    paths = [p for r in roots for p in sorted(r.glob("*/*/*/result.json"))]
    rows = []
    for p in paths:
        try:
            r = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(r, dict):
            rows.append(r)
    return rows


def run_cost_parts(r: dict, prices: dict | None = None) -> tuple[float | None, float | None]:
    """(list-price cost, part spent on models other than the agent's own) of one result,
    recomputed from its usage; the stored values otherwise."""
    model = r.get("model") or config.MODELS.get(str(r.get("agent")))
    usage = r.get("usage")
    if model and isinstance(usage, dict) and usage:
        try:
            b = cost_breakdown(model, usage, prices=prices)
        except ValueError:
            b = None
        else:
            if b is None:
                return None, None
            return b["cost_usd"], b["other_models_cost_usd"]
    c, o = r.get("cost_usd"), r.get("cost_other_models_usd")
    return (None if c is None else float(c)), (None if o is None else float(o))


def run_cost(r: dict, prices: dict | None = None) -> float | None:
    """List-price cost of one result (recomputed from its usage; stored value otherwise)."""
    return run_cost_parts(r, prices)[0]


def prepare(rows: Iterable[dict], prices: dict | None = None) -> list[dict]:
    """Counted runs only, each with ``_cost`` (imputed when missing, see
    :func:`impute_missing`), ``_cost_observed``, ``_cost_other`` and ``_tier`` set."""
    out = []
    for r in rows:
        if r.get("status") not in COUNTED or r.get("eval_error") in VOIDED_EVAL_ERRORS:
            continue
        r = dict(r)
        r["_cost_observed"], r["_cost_other"] = run_cost_parts(r, prices)
        r["_cost"] = r["_cost_observed"]
        r["_cost_imputed"] = None
        r["_tier"] = tier_of(r)
        out.append(r)
    impute_missing(out)
    return out


def impute_missing(runs: list[dict]) -> None:
    """Give each run without a cost the mean cost of its cell's (tier x agent) timeouts
    with usage, else the cell's highest observed cost; in place."""
    cells: dict[tuple[Any, Any], list[dict]] = defaultdict(list)
    for r in runs:
        cells[(r.get("_tier"), r.get("agent"))].append(r)
    for rs in cells.values():
        missing = [r for r in rs if r["_cost_observed"] is None]
        if not missing:
            continue
        timeouts = [r["_cost_observed"] for r in rs
                    if r["_cost_observed"] is not None and r.get("status") == "timeout"]
        seen = [r["_cost_observed"] for r in rs if r["_cost_observed"] is not None]
        if timeouts:
            value, basis = _mean(timeouts), "timeout_mean"
        elif seen:
            value, basis = max(seen), "cell_max"
        else:
            continue
        for r in missing:
            r["_cost"], r["_cost_imputed"] = value, basis


# --------------------------------------------------------------------------- math

def _mean(xs: list[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def _median(xs: list[float]) -> float | None:
    return median(xs) if xs else None


def cost_per_solved(runs: list[dict], key: str = "_cost") -> float:
    """Total cost / solved runs over the runs whose cost (``key``) is known: a run
    without one is left out of both, never counted at $0. inf when nothing was solved."""
    known = [r for r in runs if r.get(key) is not None]
    solved = sum(1 for r in known if r.get("correct"))
    total = sum(r[key] for r in known)
    return total / solved if solved else math.inf


def task_cost_of_pass(runs: list[dict], key: str = "_cost") -> dict[str, float]:
    """Task -> mean cost per run / success rate (inf when never solved), over the runs
    with a known cost."""
    by_task: dict[str, list[dict]] = defaultdict(list)
    for r in runs:
        if r.get(key) is not None:
            by_task[str(r.get("task"))].append(r)
    out = {}
    for t, rs in by_task.items():
        p = sum(1 for r in rs if r.get("correct")) / len(rs)
        out[t] = _mean([r[key] for r in rs]) / p if p else math.inf
    return out


def cost_of_pass(runs: list[dict]) -> tuple[float | None, float | None, int]:
    """(mean cost-of-pass over all tasks, inf if any was never solved; mean over the
    tasks solved at least once only; tasks never solved)."""
    per = task_cost_of_pass(runs)
    finite = [v for v in per.values() if not math.isinf(v)]
    unsolved = len(per) - len(finite)
    full = (math.inf if unsolved else _mean(finite)) if per else None
    return full, _mean(finite), unsolved


def cell_stats(runs: list[dict]) -> dict[str, Any]:
    n = len(runs)
    solved = sum(1 for r in runs if r.get("correct"))
    costs = [r["_cost"] for r in runs if r.get("_cost") is not None]
    observed = [r["_cost_observed"] for r in runs if r.get("_cost_observed") is not None]
    other = [r["_cost_other"] for r in runs if r.get("_cost_other") is not None]
    cli = [float(r["cli_cost_usd"]) for r in runs if r.get("cli_cost_usd") is not None]
    cop, cop_solved, unsolved = cost_of_pass(runs)
    lo, hi = wilson(solved, n)
    tokens = {}
    for k in TOKEN_KINDS:
        xs = [r["tokens"][k] for r in runs
              if isinstance(r.get("tokens"), dict) and r["tokens"].get(k) is not None]
        tokens[k] = _mean(xs)
    return {
        "n": n, "solved": solved, "success": solved / n if n else None,
        "success_ci": [lo, hi],
        "mean_cost": _mean(costs), "total_cost": sum(costs),
        "cost_per_solved": cost_per_solved(runs) if n else None,
        "mean_cost_observed": _mean(observed),
        "cost_per_solved_observed": cost_per_solved(runs, "_cost_observed") if n else None,
        "mean_other_model_cost": _mean(other),
        "cost_of_pass": cop, "cost_of_pass_solved_tasks": cop_solved,
        "unsolved_tasks": unsolved,
        "mean_cli_cost": _mean(cli), "n_cli_cost": len(cli),
        "n_cost_missing": n - len(observed),
        "n_cost_imputed": sum(1 for r in runs if r.get("_cost_imputed")),
        "n_cost_unimputable": n - len(costs),
        "median_turns": _median([r.get("turns") or 0 for r in runs]),
        "median_tool_calls": _median([r.get("tool_calls") or 0 for r in runs]),
        "median_wall_s": _median([float(r["wall_s"]) for r in runs if r.get("wall_s") is not None]),
        "mean_tokens": tokens,
        "timeouts": sum(1 for r in runs if r.get("status") == "timeout"),
    }


def _ratio(a: float, b: float) -> float:
    """a / b with inf handled: x/inf = 0, inf/x = inf, inf/inf = nan."""
    if math.isinf(a) and math.isinf(b):
        return math.nan
    if math.isinf(b):
        return 0.0
    if b == 0:
        return math.inf if a else math.nan
    return a / b


def _pct(xs: list[float], q: float) -> float | None:
    xs = sorted(x for x in xs if not math.isnan(x))
    if not xs:
        return None
    return xs[min(len(xs) - 1, max(0, int(round(q * (len(xs) - 1)))))]


def _success(runs: list[dict]) -> float:
    return sum(1 for r in runs if r.get("correct")) / len(runs) if runs else math.nan


def compare_pair(small: list[dict], big: list[dict], *, boot: int = BOOTSTRAP,
                 seed: int = BOOT_SEED) -> dict[str, Any] | None:
    """Big vs small on the tasks both ran: cost-per-solved ratio and success difference,
    bootstrap over tasks."""
    by_s: dict[str, list[dict]] = defaultdict(list)
    by_b: dict[str, list[dict]] = defaultdict(list)
    for r in small:
        by_s[str(r.get("task"))].append(r)
    for r in big:
        by_b[str(r.get("task"))].append(r)
    tasks = sorted(set(by_s) & set(by_b))
    if not tasks:
        return None

    def stats(ts: list[str]) -> tuple[float, float, float]:
        s = [r for t in ts for r in by_s[t]]
        b = [r for t in ts for r in by_b[t]]
        sc = [r["_cost"] for r in s if r.get("_cost") is not None]
        bc = [r["_cost"] for r in b if r.get("_cost") is not None]
        mean_ratio = _ratio(_mean(bc) or 0.0, _mean(sc) or 0.0) if sc and bc else math.nan
        return (_ratio(cost_per_solved(b), cost_per_solved(s)), _success(b) - _success(s),
                mean_ratio)

    point = stats(tasks)
    rng = random.Random(seed)
    draws = [stats([rng.choice(tasks) for _ in tasks]) for _ in range(boot)]
    s_all = [r for t in tasks for r in by_s[t]]
    b_all = [r for t in tasks for r in by_b[t]]
    out = {"tasks": len(tasks), "n_small": len(s_all), "n_big": len(b_all),
           "cps_ratio_observed": _ratio(cost_per_solved(b_all, "_cost_observed"),
                                        cost_per_solved(s_all, "_cost_observed"))}
    for i, key in enumerate(("cps_ratio", "success_diff", "mean_cost_ratio")):
        xs = [d[i] for d in draws]
        und = sum(1 for x in xs if math.isnan(x))
        out[key] = point[i]
        out[key + "_ci"] = [_pct(xs, 0.025), _pct(xs, 0.975)]
        out[key + "_n_undefined"] = und
        out[key + "_n_inf"] = sum(1 for x in xs if math.isinf(x))
        out[key + "_ci_unreliable"] = bool(xs) and und / len(xs) > UNDEFINED_MAX
    # cost-of-pass on the tasks both models solved at least once (comparable sets)
    cs_, cb = task_cost_of_pass(s_all), task_cost_of_pass(b_all)
    common = [t for t in tasks if not math.isinf(cs_.get(t, math.inf))
              and not math.isinf(cb.get(t, math.inf))]
    small_cop = _mean([cs_[t] for t in common])
    big_cop = _mean([cb[t] for t in common])
    out["cop_common"] = {"tasks": len(common), "small": small_cop, "big": big_cop,
                         "ratio": _ratio(big_cop, small_cop) if common else math.nan}
    return out


def escalation(small: list[dict], big: list[dict]) -> dict[str, Any] | None:
    """Small model first, big model on failure, from real runs paired by rep."""
    by_s: dict[str, list[dict]] = defaultdict(list)
    by_b: dict[str, list[dict]] = defaultdict(list)
    for r in small:
        by_s[str(r.get("task"))].append(r)
    for r in big:
        by_b[str(r.get("task"))].append(r)
    tasks = sorted(set(by_s) & set(by_b))
    if not tasks:
        return None
    n = solved = 0
    cost = 0.0
    missing = 0
    for t in tasks:
        ss = sorted(by_s[t], key=lambda r: r.get("rep") or 0)
        bs = sorted(by_b[t], key=lambda r: r.get("rep") or 0)
        for i, s in enumerate(ss):
            b = bs[i % len(bs)]
            if s.get("_cost") is None or (not s.get("correct") and b.get("_cost") is None):
                missing += 1  # unknown cost: the trajectory is left out, never priced at $0
                continue
            n += 1
            cost += s["_cost"]
            if s.get("correct"):
                solved += 1
                continue
            cost += b["_cost"]
            solved += bool(b.get("correct"))
    s_runs = [r for t in tasks for r in by_s[t]]
    b_runs = [r for t in tasks for r in by_b[t]]
    return {"tasks": len(tasks), "n": n, "success": solved / n if n else None,
            "mean_cost": cost / n if n else None,
            "cost_per_solved": cost / solved if solved else math.inf,
            "escalated": sum(1 for r in s_runs if not r.get("correct")),
            "n_cost_missing": missing,
            "small_cost_per_solved": cost_per_solved(s_runs),
            "big_cost_per_solved": cost_per_solved(b_runs),
            "small_success": _success(s_runs), "big_success": _success(b_runs)}


def sensitivity(small: list[dict], big: list[dict],
                scales: Iterable[float] = SCALES) -> dict[str, Any] | None:
    """Big model's price scaled by s: cost-per-solved ratio big/small at each s and the
    break-even multiplier."""
    tasks = {str(r.get("task")) for r in small} & {str(r.get("task")) for r in big}
    if not tasks:
        return None
    s_runs = [r for r in small if str(r.get("task")) in tasks]
    b_runs = [r for r in big if str(r.get("task")) in tasks]
    base = _ratio(cost_per_solved(b_runs), cost_per_solved(s_runs))
    return {"ratio_at_list": base,
            "ratio_by_scale": {str(s): (base * s if not math.isnan(base) else math.nan)
                               for s in scales},
            "break_even_scale": _ratio(1.0, base) if base else math.inf}


def list_price_ratio(small_model: str, big_model: str, prices: dict) -> dict[str, float]:
    keys = ("input", "cache_read", "output")
    return {k: prices[big_model][k] / prices[small_model][k] for k in keys
            if k in prices.get(big_model, {}) and prices.get(small_model, {}).get(k)}


# --------------------------------------------------------------------------- summary

def hard_arm_warnings(rows: Iterable[dict]) -> list[str]:
    """Harness defects in the hard arm's results: a step whose counted runs started from
    more than one tree, or runs voided because the evaluator rebuilt another start tree
    (``tree_check.start`` False). Empty for phase-1 rows."""
    trees: dict[str, set[str]] = defaultdict(set)
    voided: dict[str, int] = defaultdict(int)
    for r in rows:
        if tier_of(r) != HARD_ARM_TIER or r.get("status") not in COUNTED:
            continue
        task = str(r.get("task"))
        if r.get("eval_error") in VOIDED_EVAL_ERRORS \
                or (r.get("tree_check") or {}).get("start") is False:
            voided[task] += 1
        elif r.get("start_tree"):
            trees[task].add(str(r["start_tree"]))
    out = [f"{t}: counted runs started from {len(v)} different trees ({', '.join(sorted(v))})"
           for t, v in sorted(trees.items()) if len(v) > 1]
    out += [f"{t}: {n} run(s) left out, start tree differs from the one the evaluator "
            "rebuilt (tree_check.start False; re-run them)" for t, n in sorted(voided.items())]
    return out


def summarise(rows: Iterable[dict], *, prices: dict | None = None,
              boot: int = BOOTSTRAP) -> dict[str, Any]:
    prices = load_prices() if prices is None else prices
    rows = list(rows)
    warnings = hard_arm_warnings(rows)
    runs = prepare(rows, prices)
    agents = [a for a in config.COST_AGENTS if any(r.get("agent") == a for r in runs)]
    by_cell: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in runs:
        by_cell[(r["_tier"], r["agent"])].append(r)
        by_cell[("all", r["agent"])].append(r)
    has_hard_arm = any(r["_tier"] == HARD_ARM_TIER for r in runs)
    # the hard-arm tier only when it has runs: phase-1 output keeps its shape
    tiers = [t for t in TIER_ORDER if t != HARD_ARM_TIER or has_hard_arm]
    cells = {tier: {a: cell_stats(by_cell[(tier, a)]) for a in agents if by_cell[(tier, a)]}
             for tier in tiers}
    if [t for t in tiers if t != "all" and cells.get(t)] == [HARD_ARM_TIER]:
        cells["all"] = {}  # hard-arm report: "all" would repeat its only tier
    comp: dict[str, dict[str, Any]] = {}
    for small, big in pairs():
        key = f"{small}->{big}"
        per_tier = {}
        for tier in tiers:
            s, b = by_cell.get((tier, small), []), by_cell.get((tier, big), [])
            if not s or not b or not cells.get(tier):
                continue
            per_tier[tier] = {
                "compare": compare_pair(s, b, boot=boot),
                "escalation": escalation(s, b),
                "sensitivity": sensitivity(s, b),
            }
        if per_tier:
            comp[key] = {"small": small, "big": big,
                         "list_price_ratio": list_price_ratio(config.MODELS[small],
                                                              config.MODELS[big], prices),
                         "tiers": per_tier}
    tier_tasks = {t: list(ts) for t, ts in TIERS.items()}
    if has_hard_arm:
        tier_tasks[HARD_ARM_TIER] = list(HARD_STEPS)
    out = {"agents": agents, "models": {a: config.MODELS[a] for a in agents},
           "tiers": tier_tasks, "n_runs": len(runs), "cells": cells, "pairs": comp}
    if warnings:
        out["warnings"] = warnings  # only when there is one: phase-1 JSON keeps its keys
    return out


def _jsonable(x: Any) -> Any:
    if isinstance(x, float):
        if math.isnan(x):
            return None
        if math.isinf(x):
            return "inf"
        return round(x, 6)
    if isinstance(x, dict):
        return {k: _jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_jsonable(v) for v in x]
    return x


def _f(x: Any, fmt: str = "{:.4f}") -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "-"
    if isinstance(x, float) and math.isinf(x):
        return "inf"
    return fmt.format(x)


def _ci(ci: list | None, fmt: str = "{:.2f}") -> str:
    if not ci:
        return "-"
    return f"[{_f(ci[0], fmt)}, {_f(ci[1], fmt)}]"


TITLES = {"phase1": "Cost per solved task",
          "hard": "Cost per solved task: hard arm (chain steps from the reference tree)",
          "both": "Cost per solved task: phase 1 and hard arm"}


def render_markdown(s: dict[str, Any], title: str = TITLES["phase1"]) -> str:
    out = [f"# {title}", "",
           f"Runs counted (ok + timeout): {s['n_runs']}. Costs are API list prices "
           "(data/prices.json) applied to each run's token usage; `cli $` is Claude Code's "
           "own total_cost_usd. Definitions: src/aa/cost_summary.py.", ""]
    if s.get("warnings"):
        out += ["**Harness warnings** (the hard arm's runs of a step must all start from "
                "the same tree):", "", *(f"- {w}" for w in s["warnings"]), ""]
    for tier in TIER_ORDER:
        cells = s["cells"].get(tier) or {}
        if not cells:
            continue
        out += [f"## {tier}", "",
                "| agent | model | n | success [95% CI] | mean $/run | of which other models | "
                "$/solved | $/solved w/o imputation | cost-of-pass (unsolved tasks) | "
                "cost-of-pass, solved tasks only | cli $/run | med turns | med tools | "
                "med wall s | fresh in | cache write | cache read | output |",
                "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        flagged = []
        for a, c in cells.items():
            t = c["mean_tokens"]
            mark = " \\*" if c["n_cost_missing"] else ""
            out.append(
                f"| {a}{mark} | {s['models'][a]} | {c['n']} | {_f(c['success'], '{:.0%}')} "
                f"{_ci(c['success_ci'], '{:.0%}')} | {_f(c['mean_cost'])} | "
                f"{_f(c['mean_other_model_cost'])} | "
                f"{_f(c['cost_per_solved'])} | {_f(c['cost_per_solved_observed'])} | "
                f"{_f(c['cost_of_pass'])} ({c['unsolved_tasks']}) | "
                f"{_f(c['cost_of_pass_solved_tasks'])} | "
                f"{_f(c['mean_cli_cost'])} | {_f(c['median_turns'], '{:g}')} | "
                f"{_f(c['median_tool_calls'], '{:g}')} | {_f(c['median_wall_s'], '{:.0f}')} | "
                + " | ".join(_f(t[k], "{:,.0f}") for k in ("fresh_input", "cache_write",
                                                          "cache_read", "output")) + " |")
            if c["n_cost_missing"]:
                flagged.append(f"{a}: {c['n_cost_missing']} of {c['n']} runs without usage, "
                               f"{c['n_cost_imputed']} imputed, "
                               f"{c['n_cost_unimputable']} left out of cost")
        out.append("")
        if flagged:
            out += ["\\* Runs without usage (killed before the CLI reported tokens): "
                    + "; ".join(flagged) + ". Their cost is imputed (module docstring); "
                    "compare with the column without imputation.", ""]
        out += ["Cost-of-pass is inf when a task was never solved; the solved-tasks-only "
                "mean averages over different task sets per agent and is not comparable "
                "across agents.", ""]
    if s["pairs"]:
        out += ["## Bigger vs smaller model (same CLI)", "",
                "Ratio = big / small cost per solved task (< 1: the big model is cheaper per "
                "solved task). Intervals: bootstrap over tasks"
                + (" (chain steps in the hard-arm tier)" if s["cells"].get(HARD_ARM_TIER)
                   else "") + ".", "",
                "Undefined draws (neither model solves the resampled tasks) are left out of "
                "the interval and counted; `!` marks an interval with more than "
                f"{UNDEFINED_MAX:.0%} of them.", "",
                "| pair | tier | tasks | $/solved ratio [95% CI] (undefined draws) | "
                "ratio w/o imputation | success diff [95% CI] | mean $/run ratio | "
                "cost-of-pass ratio, tasks both solved (n) | break-even price x | "
                "escalate: success | escalate: $/solved | small $/solved | big $/solved |",
                "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for key, p in s["pairs"].items():
            for tier, d in p["tiers"].items():
                c, e, sen = d["compare"] or {}, d["escalation"] or {}, d["sensitivity"] or {}
                cop = c.get("cop_common") or {}
                bad = "!" if c.get("cps_ratio_ci_unreliable") else ""
                out.append(
                    f"| {key} | {tier} | {c.get('tasks', '-')} | {_f(c.get('cps_ratio'), '{:.2f}')} "
                    f"{_ci(c.get('cps_ratio_ci'))}{bad} ({c.get('cps_ratio_n_undefined', '-')}) | "
                    f"{_f(c.get('cps_ratio_observed'), '{:.2f}')} | "
                    f"{_f(c.get('success_diff'), '{:+.0%}')} "
                    f"{_ci(c.get('success_diff_ci'), '{:+.0%}')} | "
                    f"{_f(c.get('mean_cost_ratio'), '{:.2f}')} | "
                    f"{_f(cop.get('ratio'), '{:.2f}')} ({cop.get('tasks', '-')}) | "
                    f"{_f(sen.get('break_even_scale'), '{:.2f}')} | "
                    f"{_f(e.get('success'), '{:.0%}')} | {_f(e.get('cost_per_solved'))} | "
                    f"{_f(e.get('small_cost_per_solved'))} | {_f(e.get('big_cost_per_solved'))} |")
        out += ["", "### Price sensitivity (big model's price x s)", "",
                "| pair | tier | list price ratio (in / cache read / out) | "
                + " | ".join(f"s={sc:g}" for sc in SCALES) + " |",
                "|---|---|---|" + "---|" * len(SCALES)]
        for key, p in s["pairs"].items():
            lp = p["list_price_ratio"]
            lps = " / ".join(_f(lp.get(k), "{:g}") for k in ("input", "cache_read", "output"))
            for tier, d in p["tiers"].items():
                sen = d["sensitivity"] or {}
                rs = sen.get("ratio_by_scale") or {}
                out.append(f"| {key} | {tier} | {lps} | "
                           + " | ".join(_f(rs.get(str(sc)), "{:.2f}") for sc in SCALES) + " |")
        out.append("")
    return "\n".join(out) + "\n"


def write_summary(root: Path | Iterable[Path] | None = None, out_dir: Path | None = None,
                  boot: int = BOOTSTRAP, title: str = TITLES["phase1"]) -> tuple[Path, Path]:
    out_dir = out_dir or config.ROOT / "out" / "cost"
    out_dir.mkdir(parents=True, exist_ok=True)
    s = summarise(load_results(root), boot=boot)
    j, m = out_dir / "summary.json", out_dir / "summary.md"
    j.write_text(json.dumps(_jsonable(s), indent=2) + "\n")
    m.write_text(render_markdown(s, title))
    return j, m
