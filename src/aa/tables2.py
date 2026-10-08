"""Study-2 result tables (repetition vs abstraction over chains), from result files only.

`aa tables2` -> `out2/tables2.md` + `out2/summary2.json`.

Input contract (written by the chain evaluator, Task 4):

- one step result per step at
  `<runs>/<agent>/<cond>/<zone>/<chain>/T<k>/result.json` with at least
  `agent`, `cond` (`R`|`F`), `zone` (`Z1`..`Z4`), `chain` (int), `step` (1..4),
  `status` (`ok`|`timeout`|`error`|`infra`), `correct`, `consumers_passed`,
  `consumers_total`, `missed_copy`, `carried_defects` (number of previous
  steps' hidden tests failing, or a list of them), `diff` (`added`, `removed`),
  `tokens` (`input`, `output`, `cached_input`), `turns`, `tool_calls`, `wall_s`,
  and on T2 `t2_reuses_logic` (`helper` | `copy` | `reimplements` | null);
- one chain result per chain at `<runs>/<agent>/<cond>/<zone>/<chain>/chain_result.json`
  with `duplication`: `{"T0": {"clones": n, "duplicated_lines": n}, ..., "T4": {...}}`
  (`T0` = start of the chain; intermediate steps optional).

Counting rules (spec §5, as study 1):
- `infra` steps are never counted (reported as `excluded_infra`).
- `correct` only if `status == "ok"` and the hidden tests passed.
- missed copy is measured on rule steps (T1, T3) only: >= 1 consumer updated and
  >= 1 not. Zero consumers updated is *incorrect*, not a missed copy. The
  evaluator's `missed_copy` is used when present, otherwise derived from
  `consumers_passed` / `consumers_total`.
- carried defects are counted from T2 on (T1 has no previous steps).
"""

from __future__ import annotations

import json
from math import comb
from pathlib import Path
from statistics import mean, median, quantiles

from aa import config
from aa.stats import mann_whitney_u, wilson

CONDITIONS2: tuple[str, ...] = tuple(getattr(config, "CONDITIONS2", ("R", "F")))
STEPS = (1, 2, 3, 4)
RULE_STEPS = (1, 3)
ZONES = ("Z1", "Z2", "Z3", "Z4")
T2_REUSE = ("helper", "copy", "reimplements")


# --- loading ------------------------------------------------------------------------

def load_steps(runs_dir: Path) -> list[dict]:
    """Every step `result.json` under `runs_dir`, in a stable order."""
    return [json.loads(p.read_text()) for p in sorted(Path(runs_dir).rglob("result.json"))]


def load_chains(runs_dir: Path) -> list[dict]:
    """Every `chain_result.json`, with agent/cond/zone/chain filled from the path
    when the file omits them."""
    out = []
    for p in sorted(Path(runs_dir).rglob("chain_result.json")):
        d = json.loads(p.read_text())
        agent, cond, zone, chain = p.parent.parts[-4:]
        d.setdefault("agent", agent)
        d.setdefault("cond", cond)
        d.setdefault("zone", zone)
        d.setdefault("chain", chain)
        out.append(d)
    return out


# --- per-step values ----------------------------------------------------------------

def step_of(r: dict) -> int:
    s = r.get("step")
    return int(str(s).lstrip("Tt")) if s is not None else 0


def chain_id(r: dict) -> str:
    """Chains are only unique within (zone, cond): Z1 chain 0 in R and in F are different
    agent histories, so the random effect is keyed by all three."""
    return f"{r.get('zone')}/{r.get('cond')}/{r.get('chain')}"


def is_correct(r: dict) -> bool:
    return r.get("status") == "ok" and bool(r.get("correct"))


def missed_copy(r: dict) -> bool:
    if r.get("missed_copy") is not None:
        return bool(r["missed_copy"])
    k, n = int(r.get("consumers_passed") or 0), int(r.get("consumers_total") or 0)
    return 0 < k < n


def carried(r: dict) -> int:
    c = r.get("carried_defects")
    if isinstance(c, list):
        return len(c)
    return int(c or 0)


def lines_changed(r: dict) -> int:
    d = r.get("diff") or {}
    return int(d.get("added", 0)) + int(d.get("removed", 0))


def lines_added(r: dict) -> int:
    return int((r.get("diff") or {}).get("added", 0))


def total_tokens(r: dict) -> int:
    """Input + output tokens (cached input reported separately, as study 1)."""
    t = r.get("tokens") or {}
    return int(t.get("input", 0)) + int(t.get("output", 0))


# --- small helpers ------------------------------------------------------------------

def format_rate(k: int, n: int) -> str:
    if n == 0:
        return "–"
    lo, hi = wilson(k, n)
    return f"{round(100 * k / n)}% [{round(100 * lo)}–{round(100 * hi)}]"


def _rate(k: int, n: int) -> dict:
    lo, hi = wilson(k, n)
    return {"k": k, "n": n, "rate": k / n if n else None, "ci": [lo, hi],
            "cell": format_rate(k, n)}


def _fmt_p(p: float | None) -> str:
    if p is None:
        return "–"
    return "<0.001" if p < 0.001 else f"{p:.3f}"


def _num(x: float) -> float | int:
    return int(x) if float(x).is_integer() else round(float(x), 3)


def _dist(values: list[float]) -> dict:
    vals = sorted(values)
    if not vals:
        return {"n": 0, "median": None, "iqr": None}
    if len(vals) == 1:
        iqr = [vals[0], vals[0]]
    else:
        q = quantiles(vals, n=4, method="inclusive")
        iqr = [q[0], q[2]]
    return {"n": len(vals), "median": _num(median(vals)), "iqr": [_num(v) for v in iqr]}


def _fmt_dist(d: dict) -> str:
    if not d["n"]:
        return "–"
    return f"{d['median']} [{d['iqr'][0]}–{d['iqr'][1]}] (n={d['n']})"


def sign_test(wins: int, losses: int) -> float:
    """Two-sided exact sign test (ties dropped by the caller)."""
    n = wins + losses
    if n == 0:
        return 1.0
    k = min(wins, losses)
    tail = sum(comb(n, i) for i in range(k + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def _agents(steps: list[dict], chains: list[dict]) -> list[str]:
    seen = {r.get("agent") for r in steps + chains} - {None}
    return [a for a in config.AGENTS if a in seen] + sorted(seen - set(config.AGENTS))


# --- models -------------------------------------------------------------------------

def missed_copy_model(rows: list[dict]) -> dict:
    """Mixed-effects logistic `missed ~ F` with zone and chain random effects
    (statsmodels `BinomialBayesMixedGLM`, as study 1). `rows`: counted rule steps."""
    try:
        import pandas as pd
        from statsmodels.genmod.bayes_mixed_glm import BinomialBayesMixedGLM
    except ImportError:
        return {"available": False, "reason": "statsmodels not installed"}
    data = [{"y": int(missed_copy(r)), "F": int(r.get("cond") == "F"),
             "zone": str(r.get("zone")), "chain": chain_id(r)}
            for r in rows if r.get("cond") in CONDITIONS2]
    if len({d["y"] for d in data}) < 2:
        return {"available": False, "reason": "no variation in outcome"}
    if len({d["F"] for d in data}) < 2:
        return {"available": False, "reason": "only one condition present"}
    try:
        model = BinomialBayesMixedGLM.from_formula(
            "y ~ F", {"zone": "0 + C(zone)", "chain": "0 + C(chain)"}, pd.DataFrame(data))
        fit = model.fit_vb()
    except Exception as exc:  # noqa: BLE001 - report, never crash the tables
        return {"available": False, "reason": f"fit failed: {exc}"}
    coef = {name: {"mean": float(fit.fe_mean[i]), "sd": float(fit.fe_sd[i])}
            for i, name in enumerate(model.exog_names)}
    vc = {name: float(fit.vcp_mean[i]) for i, name in enumerate(model.vcp_names)}
    return {"available": True, "n": len(data), "coef": coef, "vc_log_sd": vc}


def interaction_model(rows: list[dict], outcome: str, kind: str) -> dict:
    """condition x step on `outcome` (a key of each row), chain random effect.

    kind `logistic`: BinomialBayesMixedGLM; kind `linear`: MixedLM with chain groups.
    `step` enters as a number (trend along the chain); the `F:step` coefficient is the
    H3 interaction (negative = F grows less along the chain than R).
    """
    try:
        import pandas as pd
    except ImportError:
        return {"available": False, "reason": "pandas not installed"}
    data = [{"y": row[outcome], "F": int(row["cond"] == "F"), "step": row["step"],
             "chain": row["chain"]} for row in rows if row["cond"] in CONDITIONS2]
    if len({d["y"] for d in data}) < 2:
        return {"available": False, "reason": "no variation in outcome"}
    if len({d["F"] for d in data}) < 2 or len({d["step"] for d in data}) < 2:
        return {"available": False, "reason": "needs both conditions and >= 2 steps"}
    df = pd.DataFrame(data)
    try:
        if kind == "logistic":
            from statsmodels.genmod.bayes_mixed_glm import BinomialBayesMixedGLM
            df["y"] = (df["y"] > 0).astype(int)
            model = BinomialBayesMixedGLM.from_formula(
                "y ~ F * step", {"chain": "0 + C(chain)"}, df)
            fit = model.fit_vb()
            coef = {n: {"mean": float(fit.fe_mean[i]), "sd": float(fit.fe_sd[i])}
                    for i, n in enumerate(model.exog_names)}
        else:
            import warnings

            import statsmodels.formula.api as smf
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                fit = smf.mixedlm("y ~ F * step", df, groups=df["chain"]).fit()
            coef = {n: {"mean": float(fit.fe_params[n]), "sd": float(fit.bse_fe[n]),
                        "p": float(fit.pvalues[n])} for n in fit.fe_params.index}
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "reason": f"fit failed: {exc}"}
    return {"available": True, "kind": kind, "n": len(data), "coef": coef}


# --- summary ------------------------------------------------------------------------

def _duplication_rows(chains: list[dict]) -> list[dict]:
    rows = []
    for c in chains:
        for key, v in (c.get("duplication") or {}).items():
            rows.append({"cond": c.get("cond"), "zone": c.get("zone"), "chain": chain_id(c),
                         "step": int(str(key).lstrip("Tt")),
                         "clones": int(v.get("clones", 0)),
                         "duplicated_lines": int(v.get("duplicated_lines", 0))})
    return rows


def _summarise_agent(steps: list[dict], chains: list[dict], all_steps: list[dict]) -> dict:
    by = {c: [r for r in steps if r.get("cond") == c] for c in CONDITIONS2}
    rule = {c: [r for r in by[c] if step_of(r) in RULE_STEPS] for c in CONDITIONS2}

    missed = {c: _rate(sum(missed_copy(r) for r in rule[c]), len(rule[c]))
              for c in CONDITIONS2}
    missed_by_step = {f"T{s}": {c: _rate(sum(missed_copy(r) for r in rule[c]
                                             if step_of(r) == s),
                                         sum(1 for r in rule[c] if step_of(r) == s))
                                for c in CONDITIONS2} for s in RULE_STEPS}
    correct = {f"T{s}": {c: _rate(sum(is_correct(r) for r in by[c] if step_of(r) == s),
                                  sum(1 for r in by[c] if step_of(r) == s))
                         for c in CONDITIONS2} for s in STEPS}
    coverage = {c: _dist([int(r.get("consumers_passed") or 0) / int(r["consumers_total"])
                          for r in rule[c] if r.get("consumers_total")])
                for c in CONDITIONS2}
    t2 = {c: {k: sum(1 for r in by[c] if step_of(r) == 2 and r.get("t2_reuses_logic") == k)
              for k in (*T2_REUSE, None)} for c in CONDITIONS2}
    t2 = {c: {("unknown" if k is None else k): v for k, v in d.items()} for c, d in t2.items()}

    efficiency = {}
    for name, fn in (("lines_added", lines_added), ("lines_changed", lines_changed),
                     ("tokens", total_tokens),
                     ("cached_input", lambda r: int((r.get("tokens") or {})
                                                    .get("cached_input", 0))),
                     ("turns", lambda r: int(r.get("turns") or 0)),
                     ("tool_calls", lambda r: int(r.get("tool_calls") or 0)),
                     ("wall_s", lambda r: float(r.get("wall_s") or 0))):
        per_step = {f"T{s}": {c: _dist([fn(r) for r in by[c] if step_of(r) == s])
                              for c in CONDITIONS2} for s in STEPS}
        allc = {c: _dist([fn(r) for r in by[c]]) for c in CONDITIONS2}
        u, p = mann_whitney_u([fn(r) for r in by.get("R", [])],
                              [fn(r) for r in by.get("F", [])])
        # Per-zone sign test: in how many zones is F's median below R's.
        wins = losses = 0
        for z in sorted({r.get("zone") for r in steps}):
            rv = [fn(r) for r in by.get("R", []) if r.get("zone") == z]
            fv = [fn(r) for r in by.get("F", []) if r.get("zone") == z]
            if rv and fv:
                mr, mf = median(rv), median(fv)
                wins += mf < mr
                losses += mf > mr
        efficiency[name] = {"by_step": per_step, "all": allc,
                            "mann_whitney_R_vs_F": {"u": u, "p": p},
                            "zones_F_lower": wins, "zones_F_higher": losses,
                            "sign_p": sign_test(wins, losses)}

    # Cost growth: T4 tokens / T1 tokens within each chain.
    growth = {}
    for c in CONDITIONS2:
        ratios = []
        for cid in sorted({chain_id(r) for r in by[c]}):
            t1 = [total_tokens(r) for r in by[c] if chain_id(r) == cid and step_of(r) == 1]
            t4 = [total_tokens(r) for r in by[c] if chain_id(r) == cid and step_of(r) == 4]
            if t1 and t4 and t1[0] > 0:
                ratios.append(t4[0] / t1[0])
        growth[c] = _dist(ratios)

    # Carried defects, condition x step (T2..T4).
    carried_rows = [{"cond": r.get("cond"), "step": step_of(r), "chain": chain_id(r),
                     "carried": carried(r)} for r in steps if step_of(r) >= 2]
    carried_tab = {f"T{s}": {c: {**_rate(sum(1 for x in carried_rows if x["cond"] == c
                                             and x["step"] == s and x["carried"] > 0),
                                         sum(1 for x in carried_rows if x["cond"] == c
                                             and x["step"] == s)),
                                 "mean_count": _num(mean(xs)) if (xs := [
                                     x["carried"] for x in carried_rows
                                     if x["cond"] == c and x["step"] == s]) else None}
                             for c in CONDITIONS2} for s in STEPS[1:]}

    dup_rows = _duplication_rows(chains)
    dup_tab = {}
    for s in sorted({d["step"] for d in dup_rows}):
        dup_tab[f"T{s}"] = {}
        for c in CONDITIONS2:
            sel = [d for d in dup_rows if d["cond"] == c and d["step"] == s]
            dup_tab[f"T{s}"][c] = {
                "n": len(sel),
                "clones_mean": _num(mean(d["clones"] for d in sel)) if sel else None,
                "dup_lines_mean": _num(mean(d["duplicated_lines"] for d in sel))
                if sel else None}
    dup_growth = {}
    for c in CONDITIONS2:
        deltas = []
        for ch in [x for x in chains if x.get("cond") == c]:
            d = ch.get("duplication") or {}
            if "T0" in d and "T4" in d:
                deltas.append(int(d["T4"].get("duplicated_lines", 0))
                              - int(d["T0"].get("duplicated_lines", 0)))
        dup_growth[c] = _dist(deltas)

    zones = sorted({r.get("zone") for r in steps}, key=str)
    per_zone = {z: {c: {
        "missed_copy": _rate(sum(missed_copy(r) for r in rule[c] if r.get("zone") == z),
                             sum(1 for r in rule[c] if r.get("zone") == z)),
        "correct": _rate(sum(is_correct(r) for r in by[c] if r.get("zone") == z),
                         sum(1 for r in by[c] if r.get("zone") == z)),
        "tokens": _dist([total_tokens(r) for r in by[c] if r.get("zone") == z]),
        "lines_added": _dist([lines_added(r) for r in by[c] if r.get("zone") == z]),
    } for c in CONDITIONS2} for z in zones}

    return {
        "n_by_status": {c: {s: sum(1 for r in by[c] if r.get("status") == s)
                            for s in sorted({str(r.get("status")) for r in by[c]})}
                        for c in CONDITIONS2},
        "excluded_infra": sum(1 for r in all_steps if r.get("status") == "infra"),
        "missed_copy": missed,
        "missed_copy_by_step": missed_by_step,
        "missed_copy_model": missed_copy_model(rule.get("R", []) + rule.get("F", [])),
        "coverage": coverage,
        "correct_by_step": correct,
        "t2_reuse": t2,
        "efficiency": efficiency,
        "cost_growth_T4_over_T1": growth,
        "carried_defects": carried_tab,
        "carried_defects_model": interaction_model(carried_rows, "carried", "logistic"),
        "duplication": dup_tab,
        "duplication_growth_T0_to_T4": dup_growth,
        "duplication_model": interaction_model(
            [{**d, "y": d["duplicated_lines"]} for d in dup_rows], "y", "linear"),
        "per_zone": per_zone,
    }


def summarise(steps: list[dict], chains: list[dict] | None = None) -> dict:
    chains = chains or []
    out = {}
    for agent in _agents(steps, chains):
        mine = [r for r in steps if r.get("agent") == agent]
        out[agent] = _summarise_agent(
            [r for r in mine if r.get("status") != "infra"],
            [c for c in chains if c.get("agent") == agent], mine)
    return out


# --- markdown -----------------------------------------------------------------------

def _model_line(m: dict, term: str) -> str:
    if not m.get("available"):
        return f"unavailable: {m['reason']}"
    co = m["coef"].get(term)
    if not co:
        return "–"
    p = f", p = {_fmt_p(co['p'])}" if "p" in co else ""
    return f"{term} = {co['mean']:.2f} (sd {co['sd']:.2f}{p}), n = {m['n']}"


def render_markdown(summary: dict) -> str:
    C = CONDITIONS2
    head = "| | " + " | ".join(C) + " |"
    sep = "|---" * (len(C) + 1) + "|"
    lines = ["# Study 2 results tables", "",
             "Generated by `aa tables2` from `result.json` / `chain_result.json` files. "
             "Rates are `rate [Wilson 95% CI]`; distributions are `median [IQR] (n)`; "
             "`infra` steps excluded, `timeout` counts as not correct.", ""]
    for agent, s in summary.items():
        lines += [f"## {agent}", "",
                  "Steps counted: " + ", ".join(
                      f"{c} {sum(s['n_by_status'][c].values())}" for c in C)
                  + f"; infra excluded: {s['excluded_infra']}.", ""]

        lines += ["### Missed copy on rule steps (T1, T3) — H1", "", head, sep,
                  "| T1+T3 | " + " | ".join(s["missed_copy"][c]["cell"] for c in C) + " |"]
        for st, row in s["missed_copy_by_step"].items():
            lines.append(f"| {st} | " + " | ".join(row[c]["cell"] for c in C) + " |")
        lines.append("| consumer coverage | "
                     + " | ".join(_fmt_dist(s["coverage"][c]) for c in C) + " |")
        lines += ["", "Mixed-effects logistic (zone and chain random effects): "
                  + _model_line(s["missed_copy_model"], "F")
                  + " (log-odds of F vs R).", ""]

        lines += ["### Correct per step", "", head, sep]
        for st, row in s["correct_by_step"].items():
            lines.append(f"| {st} | " + " | ".join(row[c]["cell"] for c in C) + " |")
        lines += ["", "T2 new consumer: " + "; ".join(
            f"{c} " + ", ".join(f"{k} {v}" for k, v in s["t2_reuse"][c].items()) for c in C)
            + ".", ""]

        lines += ["### Efficiency per step — H2", ""]
        for name, e in s["efficiency"].items():
            lines += [f"**{name}**", "", head, sep]
            for st, row in e["by_step"].items():
                lines.append(f"| {st} | " + " | ".join(_fmt_dist(row[c]) for c in C) + " |")
            lines.append("| all | " + " | ".join(_fmt_dist(e["all"][c]) for c in C) + " |")
            mw = e["mann_whitney_R_vs_F"]
            lines += ["", f"Mann-Whitney R vs F: U = {mw['u']:g}, p = {_fmt_p(mw['p'])}; "
                      f"zones with F median lower {e['zones_F_lower']}, higher "
                      f"{e['zones_F_higher']} (sign test p = {_fmt_p(e['sign_p'])}).", ""]
        lines += ["Cost growth (T4 tokens / T1 tokens per chain): " + "; ".join(
            f"{c} {_fmt_dist(s['cost_growth_T4_over_T1'][c])}" for c in C) + ".", ""]

        lines += ["### Carried defects, condition x step — H3", "",
                  "| step | " + " | ".join(f"{c} any (mean count)" for c in C) + " |", sep]
        for st, row in s["carried_defects"].items():
            lines.append(f"| {st} | " + " | ".join(
                f"{row[c]['cell']} ({'–' if row[c]['mean_count'] is None else row[c]['mean_count']})"
                for c in C) + " |")
        lines += ["", "Mixed-effects logistic (chain random effect): "
                  + _model_line(s["carried_defects_model"], "F:step") + ".", ""]

        lines += ["### Duplication (jscpd, zone files), condition x step — H3", "",
                  "| step | " + " | ".join(f"{c} clones / dup. lines (n)" for c in C) + " |",
                  sep]
        for st, row in s["duplication"].items():
            lines.append(f"| {st} | " + " | ".join(
                "–" if not row[c]["n"] else
                f"{row[c]['clones_mean']} / {row[c]['dup_lines_mean']} ({row[c]['n']})"
                for c in C) + " |")
        lines += ["", "Duplicated lines T4 − T0 per chain: " + "; ".join(
            f"{c} {_fmt_dist(s['duplication_growth_T0_to_T4'][c])}" for c in C) + ".",
            "Mixed linear model (chain random effect): "
            + _model_line(s["duplication_model"], "F:step") + ".", ""]

        lines += ["### Per zone", "",
                  "| zone | cond | missed copy | correct | tokens | lines added |",
                  "|---|---|---|---|---|---|"]
        for z, row in s["per_zone"].items():
            for c in C:
                v = row[c]
                lines.append(f"| {z} | {c} | {v['missed_copy']['cell']} | "
                             f"{v['correct']['cell']} | {_fmt_dist(v['tokens'])} | "
                             f"{_fmt_dist(v['lines_added'])} |")
        lines += ["", "Differences are read with their intervals; nothing near p = 0.05 "
                  "is read as an effect on its own.", ""]
    return "\n".join(lines)


def build(runs_dir: Path, out_dir: Path) -> dict:
    """Write `tables2.md` and `summary2.json` into `out_dir`; return the summary."""
    summary = summarise(load_steps(runs_dir), load_chains(runs_dir))
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "tables2.md").write_text(render_markdown(summary))
    (out_dir / "summary2.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    return summary
