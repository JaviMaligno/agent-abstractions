"""List-price cost of one agent run from its parsed token usage (cost-per-task study).

``cost_usd(model, usage)`` is pure: ``usage`` is the ``Usage`` record of
``aa.agents`` as a dict (``agent.json["usage"]``), prices come from
``data/prices.json`` (USD per million tokens, the API list price, not the
subscription the runs are actually paid with).

Billed kinds and the price each one takes:

  fresh_input_tokens      input
  cache_write_5m_tokens   cache_write_5m          (Claude)
  cache_write_1h_tokens   cache_write_1h          (Claude; 2x input)
  other cache writes      cache_write_30m (OpenAI), else cache_write_5m
  cache_read_tokens       cache_read
  output_tokens           output (reasoning / thinking tokens are already inside)

Long-context tiers (a model entry with ``_long_threshold`` and ``_long``: Haiku above
100K prompt tokens, the OpenAI models above 272K) are priced *per request*:

- Claude: the stream's assistant events give each request's prompt split
  (``usage["requests"]``). For every kind, the share of its tokens that sits in
  requests whose prompt (fresh + cache writes + cache reads) exceeds the threshold is
  priced at the long tier, the rest at the short tier; totals still come from the
  ``result`` events, so only the split comes from the per-request data. Per-request
  output counts are streaming snapshots, so output is split by their shares (by
  request count when they are all zero).
- Codex: ``codex exec --json`` reports one aggregate usage per run, no per-request
  prompt size, so every token is priced at the short tier
  (``long_context_basis="assumed_short"``). Codex compacts its context well below
  272K in practice, but this is an approximation: a lower bound on the cost if any
  request did go over.

Claude runs price every model call, not only the main loop (``usage["model_usage"]``,
``basis="model_usage"``). Claude Code's ``result.usage`` covers the main agent loop only;
Task subagents, compaction and other helper calls (possibly on another model, e.g. Haiku
helpers in an Opus run) are only in the results' per-model ``modelUsage``. Each model is
priced at its own entry in prices.json (an id with a suffix, e.g. a dated snapshot,
takes the longest price key it starts with; a model with no price is listed in
``unpriced_models`` and left out of the cost). For the run's own model, every kind is
the larger of its ``modelUsage`` count and the main-loop count. ``modelUsage`` has no
5 min / 1 h split of the cache writes: writes beyond the main loop's take the main
loop's 1 h share, or are taken as 1 h writes when the main loop wrote nothing (Claude
Code writes 1 h entries). Long-context tiers use each model's own requests in
``usage["requests"]`` (requests without a model belong to the run's model); a model
with no request there is priced at the short tier (``assumed_short``). The cost of the
run's own model and of the other models are reported apart (``main_model_cost_usd``,
``other_models_cost_usd``, ``by_model``).

Legacy usage records (studies 1-3, before the billed kinds were kept) have only
input/cached/output: fresh = input - cached and cache writes are priced as fresh
input (``basis="legacy"``), which under-prices Claude's cache writes.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from aa import config

PRICES_FILE = config.ROOT / "data" / "prices.json"
PER_TOKEN = 1e-6  # prices are per million tokens
KINDS = ("fresh", "cache_write_5m", "cache_write_1h", "cache_write_other", "cache_read", "output")
_REQUEST_KEY = {"fresh": "fresh", "cache_write_5m": "cache_write_5m",
                "cache_write_1h": "cache_write_1h", "cache_read": "cache_read",
                "output": "output"}


@lru_cache(maxsize=4)
def _load(path: str) -> dict[str, Any]:
    return json.loads(Path(path).read_text())


def load_prices(path: Path | None = None) -> dict[str, Any]:
    """Model -> price entry from ``data/prices.json`` (keys starting with ``_`` dropped)."""
    return {k: v for k, v in _load(str(path or PRICES_FILE)).items() if not k.startswith("_")}


def _price(entry: dict[str, Any], kind: str) -> float:
    """Short-tier USD per million tokens of one billed kind."""
    if kind == "fresh":
        return float(entry["input"])
    if kind == "cache_read":
        return float(entry["cache_read"])
    if kind == "output":
        return float(entry["output"])
    if kind == "cache_write_5m":
        return float(entry.get("cache_write_5m", entry.get("cache_write_30m", entry["input"])))
    if kind == "cache_write_1h":
        return float(entry.get("cache_write_1h", 2 * float(entry["input"])))
    # cache_write_other: OpenAI's 30-minute writes, else the 5-minute price
    return float(entry.get("cache_write_30m", entry.get("cache_write_5m", entry["input"])))


def _long_price(entry: dict[str, Any], kind: str) -> float:
    """Long-tier price; a kind the tier does not list scales with the input price."""
    long = entry.get("_long") or {}
    key = {"fresh": "input", "cache_read": "cache_read", "output": "output",
           "cache_write_5m": "cache_write_5m", "cache_write_1h": "cache_write_1h",
           "cache_write_other": "cache_write_30m" if "cache_write_30m" in entry
           else "cache_write_5m"}[kind]
    if key in long:
        return float(long[key])
    return _price(entry, kind) * float(long.get("input", entry["input"])) / float(entry["input"])


def _tokens(usage: dict[str, Any]) -> tuple[dict[str, int], str] | None:
    """Billed token counts per kind, and the basis (``kinds`` or ``legacy``); None when
    the run reported no usage (a Codex run killed before ``turn.completed``)."""
    if usage.get("input_tokens") is None or usage.get("output_tokens") is None:
        return None
    out = int(usage.get("output_tokens") or 0)
    if "fresh_input_tokens" in usage and usage.get("fresh_input_tokens") is not None:
        w5 = int(usage.get("cache_write_5m_tokens") or 0)
        w1 = int(usage.get("cache_write_1h_tokens") or 0)
        wall = int(usage.get("cache_write_tokens") or 0)
        return ({"fresh": int(usage.get("fresh_input_tokens") or 0), "cache_write_5m": w5,
                 "cache_write_1h": w1, "cache_write_other": max(0, wall - w5 - w1),
                 "cache_read": int(usage.get("cache_read_tokens") or 0), "output": out},
                "kinds")
    cached = int(usage.get("cached_input_tokens") or 0)
    return ({"fresh": max(0, int(usage.get("input_tokens") or 0) - cached),
             "cache_write_5m": 0, "cache_write_1h": 0, "cache_write_other": 0,
             "cache_read": cached, "output": out}, "legacy")


def _long_shares(requests: list[dict[str, Any]], threshold: int) -> dict[str, float]:
    """Per kind, the share of its tokens that sits in requests over ``threshold``."""
    def prompt(r: dict[str, Any]) -> int:
        return sum(int(r.get(k) or 0) for k in ("fresh", "cache_write_5m", "cache_write_1h",
                                                "cache_read"))
    long = [prompt(r) > threshold for r in requests]
    shares: dict[str, float] = {}
    for kind in KINDS:
        keys = ("cache_write_5m", "cache_write_1h") if kind == "cache_write_other" \
            else (_REQUEST_KEY[kind],)
        tot = sum(int(r.get(k) or 0) for r in requests for k in keys)
        if tot:
            shares[kind] = sum(int(r.get(k) or 0) for r, lg in zip(requests, long) if lg
                               for k in keys) / tot
        else:
            shares[kind] = sum(long) / len(long)
    return shares


def _priced(entry: dict[str, Any], toks: dict[str, float], requests: list[dict[str, Any]],
            scale: float) -> tuple[dict[str, float], str, dict[str, float]]:
    """(USD per kind, long-context basis, long shares) of one model's tokens."""
    threshold = entry.get("_long_threshold")
    if not threshold or not entry.get("_long"):
        shares, lc_basis = dict.fromkeys(KINDS, 0.0), "none"
    elif requests:
        shares, lc_basis = _long_shares(requests, int(threshold)), "per_request"
    else:
        shares, lc_basis = dict.fromkeys(KINDS, 0.0), "assumed_short"
    by_kind = {}
    for kind in KINDS:
        s = shares[kind]
        p = (1 - s) * _price(entry, kind) + s * _long_price(entry, kind)
        by_kind[kind] = toks[kind] * p * PER_TOKEN * scale
    return by_kind, lc_basis, shares


def resolve_model(name: str, prices: dict[str, Any]) -> str | None:
    """Price key of a reported model id: exact, else the longest key it starts with."""
    if name in prices:
        return name
    keys = [k for k in prices if name.startswith(k)]
    return max(keys, key=len) if keys else None


def _by_model(model: str, entry: dict[str, Any], toks: dict[str, int],
              usage: dict[str, Any], prices: dict[str, Any], scale: float) -> dict[str, Any]:
    """Claude run priced per model from ``usage["model_usage"]`` (module docstring)."""
    agg: dict[str, dict[str, int]] = {}
    unpriced: dict[str, dict[str, int]] = {}
    for name, e in (usage.get("model_usage") or {}).items():
        if not isinstance(e, dict):
            continue
        key = resolve_model(str(name), prices)
        dst = agg if key else unpriced
        d = dst.setdefault(key or str(name), {"fresh": 0, "cache_write": 0, "cache_read": 0,
                                               "output": 0})
        for k in d:
            d[k] += int(e.get(k) or 0)
    loop_w = toks["cache_write_5m"] + toks["cache_write_1h"] + toks["cache_write_other"]
    share_1h = (toks["cache_write_1h"] / loop_w) if loop_w else 1.0
    main = agg.setdefault(model, {"fresh": 0, "cache_write": 0, "cache_read": 0, "output": 0})
    main["fresh"] = max(main["fresh"], toks["fresh"])
    main["cache_write"] = max(main["cache_write"], loop_w)
    main["cache_read"] = max(main["cache_read"], toks["cache_read"])
    main["output"] = max(main["output"], toks["output"])
    requests = usage.get("requests") or []
    by_model: dict[str, Any] = {}
    by_kind = dict.fromkeys(KINDS, 0.0)
    tokens = dict.fromkeys(KINDS, 0.0)
    main_lc, main_shares = "none", dict.fromkeys(KINDS, 0.0)
    for m, e in agg.items():
        if m == model:
            extra = e["cache_write"] - loop_w
            w1h = toks["cache_write_1h"] + share_1h * extra
            w5 = toks["cache_write_5m"] + (1 - share_1h) * extra
            wother = toks["cache_write_other"]
        else:
            w1h, w5, wother = share_1h * e["cache_write"], (1 - share_1h) * e["cache_write"], 0
        mt = {"fresh": e["fresh"], "cache_write_5m": w5, "cache_write_1h": w1h,
              "cache_write_other": wother, "cache_read": e["cache_read"], "output": e["output"]}
        reqs = [r for r in requests if (r.get("model") or model) == m]
        bk, lc, sh = _priced(prices[m], mt, reqs, scale)
        if m == model:
            main_lc, main_shares = lc, sh
        by_model[m] = {"cost_usd": sum(bk.values()), "long_context_basis": lc,
                       "tokens": {k: round(v) for k, v in mt.items()}}
        for k in KINDS:
            by_kind[k] += bk[k]
            tokens[k] += mt[k]
    main_cost = by_model[model]["cost_usd"]
    total = sum(v["cost_usd"] for v in by_model.values())
    return {"cost_usd": total, "by_kind": by_kind,
            "tokens": {k: round(v) for k, v in tokens.items()},
            "basis": "model_usage", "long_context_basis": main_lc,
            "long_share": {k: round(v, 4) for k, v in main_shares.items()},
            "by_model": by_model, "main_model_cost_usd": main_cost,
            "other_models_cost_usd": total - main_cost, "unpriced_models": unpriced,
            "cache_write_1h_share": round(share_1h, 4)}


def cost_breakdown(model: str, usage: dict[str, Any], *, prices: dict[str, Any] | None = None,
                   scale: float = 1.0) -> dict[str, Any] | None:
    """``{"cost_usd", "by_kind": {kind: usd}, "tokens": {kind: n}, "basis",
    "long_context_basis", "long_share", "main_model_cost_usd", "other_models_cost_usd",
    "by_model", "unpriced_models"}`` for one run, or None when the run has no usage.
    ``scale`` multiplies every price (price-ratio sensitivity). ValueError for a model
    without a price."""
    prices = load_prices() if prices is None else prices
    if model not in prices:
        raise ValueError(f"no price for model {model!r}")
    entry = prices[model]
    got = _tokens(usage)
    if got is None:
        return None
    toks, basis = got
    if basis == "kinds" and isinstance(usage.get("model_usage"), dict) and usage["model_usage"]:
        return _by_model(model, entry, toks, usage, prices, scale)
    by_kind, lc_basis, shares = _priced(entry, toks, usage.get("requests") or [], scale)
    total = sum(by_kind.values())
    return {"cost_usd": total, "by_kind": by_kind, "tokens": toks,
            "basis": basis, "long_context_basis": lc_basis,
            "long_share": {k: round(v, 4) for k, v in shares.items()},
            "by_model": {model: {"cost_usd": total, "long_context_basis": lc_basis,
                                 "tokens": dict(toks)}},
            "main_model_cost_usd": total, "other_models_cost_usd": 0.0,
            "unpriced_models": {}}


def cost_usd(model: str, usage: dict[str, Any], *, prices: dict[str, Any] | None = None,
             scale: float = 1.0) -> float | None:
    """List-price USD of one run (see the module docstring); None without usage."""
    b = cost_breakdown(model, usage, prices=prices, scale=scale)
    return None if b is None else b["cost_usd"]
