"""Agent transcript parsers and outcome classification.

Token accounting is normalised across agents (kept for studies 1-3):
  input_tokens         all prompt tokens, cached ones included
  cached_input_tokens  the cached subset (Claude: cache reads; Codex: cached_input_tokens)
  output_tokens        completion tokens (Codex: reasoning tokens are part of output)

Cost accounting (cost-per-task study, docs/specs/2026-12-01-cost-per-task-design.md)
keeps every billed kind apart, since each has its own price (``aa.cost``):
  fresh_input_tokens     prompt tokens neither read from nor written to the cache
  cache_write_tokens     tokens written to the prompt cache (Claude cache_creation;
                         Codex cache_write_input_tokens)
  cache_write_5m_tokens  / cache_write_1h_tokens: Claude's split of the writes by TTL
  cache_read_tokens      tokens read from the cache (= cached_input_tokens)
  reasoning_output_tokens  Codex reasoning / Claude thinking, already inside output
  cli_cost_usd           Claude Code's own ``total_cost_usd``: a running total per
                         query() call, so the latest (highest) value, never a sum
  requests               Claude only: per API request prompt/output split and model,
                         used for per-request long-context price tiers
  model_usage            Claude only: billed kinds per model for every call of the run
                         (main loop, Task subagents, compaction and other helpers),
                         from the results' ``modelUsage``; ``result.usage`` is the main
                         loop only (Claude Code 2.1.333's own schema description)
  model_usage_basis      since_last_result (summed per-result deltas) / cumulative (the
                         latest ``modelUsage``) / per_message (no result at all) / None
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Literal

from aa import config

Outcome = Literal["ok", "timeout", "infra"]


@dataclass
class Usage:
    """Token fields are None when the stream never reported them (a killed ``codex
    exec`` emits no ``turn.completed``): missing, not zero (study-3 pilot, blocking
    item 3). ``turns`` and ``tool_calls`` are counted from the stream itself."""
    input_tokens: int | None = 0
    output_tokens: int | None = 0
    cached_input_tokens: int | None = 0
    turns: int = 0
    tool_calls: int = 0
    # cost-per-task study: billed kinds kept apart (see the module docstring)
    fresh_input_tokens: int | None = 0
    cache_write_tokens: int | None = 0
    cache_write_5m_tokens: int | None = 0
    cache_write_1h_tokens: int | None = 0
    cache_read_tokens: int | None = 0
    reasoning_output_tokens: int | None = 0
    cli_cost_usd: float | None = None
    requests: list[dict[str, Any]] = field(default_factory=list)
    model_usage: dict[str, dict[str, int]] = field(default_factory=dict)
    model_usage_basis: str | None = None

    @property
    def tokens_missing(self) -> bool:
        return self.input_tokens is None or self.output_tokens is None


_INFRA_PATTERNS = [
    r"usage limit",
    r"rate[ _-]?limit",
    r"\b429\b",
    r"too many requests",
    r"overloaded",
    r"\b529\b",
    r"insufficient_quota",
    r"exceeded your (current )?quota",
    r"credit balance is too low",
    r"authentication_error",
    r"invalid (api key|bearer token)",
    r"oauth token (has )?(expired|revoked)",
    r"\b401\b.*unauthori[sz]ed|unauthori[sz]ed.*\b401\b",
    r"please run /login",
    r"not logged in",
    r"stream disconnected",
    r"\b50[234]\b.*(bad gateway|service unavailable|gateway timeout)",
]
_INFRA_RE = re.compile("|".join(f"(?:{p})" for p in _INFRA_PATTERNS), re.IGNORECASE)
# A final agent message longer than this is a real answer that may merely mention
# "rate limit" or "429" (e.g. the task is about HTTP handling); only short final
# messages are treated as infra notices unless the CLI flags them as errors.
_SHORT_NOTICE = 400


def classify_infra(text: str) -> bool:
    """True for usage-limit / rate-limit / overloaded / auth messages."""
    return bool(text) and _INFRA_RE.search(text) is not None


def _infra_http(status: Any) -> bool:
    """HTTP statuses that mean quota/auth/overload rather than an agent failure."""
    try:
        code = int(status)
    except (TypeError, ValueError):
        return False
    return code in (401, 403, 429, 529) or 500 <= code < 600


def _events(lines: Iterable[str]) -> list[dict[str, Any]]:
    out = []
    for ln in lines:
        ln = ln.strip()
        if not ln.startswith("{"):
            continue
        try:
            ev = json.loads(ln)
        except json.JSONDecodeError:
            continue
        if isinstance(ev, dict):
            out.append(ev)
    return out


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(b.get("text", "") for b in content
                        if isinstance(b, dict) and b.get("type") == "text")
    return ""


def _int(v: Any) -> int:
    """Token count from a stream field; anything that is not a number (a new CLI's
    nested object, a string) counts as 0 instead of breaking the parse."""
    if isinstance(v, bool):
        return 0
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _float(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- Claude

_CLAUDE_KINDS = ("fresh", "cache_write", "cache_write_5m", "cache_write_1h", "cache_read",
                 "output", "thinking")


def _claude_detail(u: dict[str, Any]) -> dict[str, int]:
    """Billed kinds of one Claude ``usage`` object. ``cache_creation`` splits the writes
    by TTL (``ephemeral_5m_input_tokens`` / ``ephemeral_1h_input_tokens``; Claude Code
    2.1.289 wrote 1 h entries); without that split, or for a remainder it does not
    cover, the writes count as 5 min ones (the cheaper tier: a lower bound)."""
    fresh = _int(u.get("input_tokens"))
    created = _int(u.get("cache_creation_input_tokens"))
    read = _int(u.get("cache_read_input_tokens"))
    split = u.get("cache_creation") if isinstance(u.get("cache_creation"), dict) else {}
    w1h = min(_int(split.get("ephemeral_1h_input_tokens")), created)
    w5m = created - w1h
    det = u.get("output_tokens_details") if isinstance(u.get("output_tokens_details"), dict) \
        else {}
    return {"fresh": fresh, "cache_write": created, "cache_write_5m": w5m,
            "cache_write_1h": w1h, "cache_read": read, "output": _int(u.get("output_tokens")),
            "thinking": _int(det.get("thinking_tokens"))}


_MU_KINDS = ("fresh", "cache_write", "cache_read", "output")


def _model_usage_of(d: Any) -> dict[str, dict[str, int]]:
    """``modelUsage`` / ``model_usage_since_last_result`` -> model -> billed kinds
    (keyed by ``canonicalModel`` when present)."""
    out: dict[str, dict[str, int]] = {}
    if not isinstance(d, dict):
        return out
    for k, v in d.items():
        if not isinstance(v, dict):
            continue
        name = str(v.get("canonicalModel") or k)
        e = out.setdefault(name, dict.fromkeys(_MU_KINDS, 0))
        e["fresh"] += _int(v.get("inputTokens"))
        e["cache_write"] += _int(v.get("cacheCreationInputTokens"))
        e["cache_read"] += _int(v.get("cacheReadInputTokens"))
        e["output"] += _int(v.get("outputTokens"))
    return out


def _add_mu(into: dict[str, dict[str, int]], model: str, part: dict[str, int]) -> None:
    e = into.setdefault(model, dict.fromkeys(_MU_KINDS, 0))
    for k in _MU_KINDS:
        e[k] += int(part.get(k) or 0)


def _claude_model_usage(results: list[dict[str, Any]], per_msg: dict[str, dict[str, int]],
                        msg_model: dict[str, str], tail: Iterable[str]
                        ) -> tuple[dict[str, dict[str, int]], str | None]:
    """Per-model billed kinds of every call (see ``Usage.model_usage``).

    Claude Code 2.1.333 documents ``modelUsage`` as cumulative within a query() call
    (each result carries the running total: read the latest, never sum) and
    ``model_usage_since_last_result`` as the per-result delta that is safe to sum. The
    deltas are summed when every result has them; otherwise the latest ``modelUsage``
    is taken (the largest one: a crash result may carry zeroed totals). Assistant
    messages after the last result (a segment cut before its result) are added per
    message, by their model; with no result at all every message is."""
    mu: dict[str, dict[str, int]] = {}
    basis: str | None = None
    since = [r.get("model_usage_since_last_result") for r in results]
    if results and all(isinstance(x, dict) for x in since):
        for x in since:
            for m, part in _model_usage_of(x).items():
                _add_mu(mu, m, part)
        basis = "since_last_result"
    else:
        best, best_tot = None, -1
        for r in results:
            if isinstance(r.get("modelUsage"), dict):
                cand = _model_usage_of(r["modelUsage"])
                tot = sum(sum(e.values()) for e in cand.values())
                if tot >= best_tot:
                    best, best_tot = cand, tot
        if best is not None:
            mu, basis = best, "cumulative"
    if not results:
        basis = "per_message" if per_msg else None
    if basis is None:
        return {}, None
    for m in tail:
        model = msg_model.get(m)
        if m in per_msg and model and model != "<synthetic>":
            p = per_msg[m]
            _add_mu(mu, model, {"fresh": p["fresh"], "cache_write": p["cache_write"],
                                "cache_read": p["cache_read"], "output": p["output"]})
    return mu, basis


def parse_claude_stream(lines: Iterable[str]) -> tuple[Usage, Outcome]:
    """Parse `claude -p --output-format stream-json --verbose` stdout.

    Events (checked against the real stream in tests/fixtures/claude-stream-ok.jsonl,
    Claude Code 2.1.289): `system` (subtype init), `assistant` (message with
    `id`, `model`, content blocks and per-message `usage`), `user` (tool
    results), `rate_limit_event` (`rate_limit_info.status`: allowed /
    allowed_warning / rejected), and a final `result` with `subtype`,
    `is_error`, `num_turns`, `result` text, `api_error_status` and aggregate
    `usage` {input_tokens, cache_creation_input_tokens, cache_read_input_tokens,
    output_tokens, cache_creation {ephemeral_5m_input_tokens, ephemeral_1h_input_tokens}}
    and `total_cost_usd`. Unknown fields are ignored and non-numeric counts read as 0,
    so newer CLIs (2.1.333) that add fields parse the same. `result.usage` covers the
    main agent loop only; `modelUsage` (per model, cumulative) covers subagents and
    helper calls too and feeds ``Usage.model_usage`` (priced per model by ``aa.cost``).
    The per-message `output_tokens` in `assistant` events are
    streaming snapshots (lower than the final count), so the `result` usage is
    authoritative; the per-message sum (de-duplicated by message id) is only a
    fallback for streams cut before `result`.

    When background tasks finish after the answer, Claude Code wakes the agent and
    writes one more `result` per wake, each with that segment's own `usage` and
    `num_turns` (study-3 pilot, blocking item 2: e.g. 23 + 3 + 2 turns). Usage and
    turns are the sum over every `result`, plus the per-message usage of assistant
    messages after the last `result` (a segment cut before its own `result`). The
    outcome is read from the last `result`.
    """
    evs = _events(lines)
    per_msg: dict[str, dict[str, int]] = {}
    requests: list[str] = []  # non-synthetic message ids with usage, in stream order
    msg_model: dict[str, str] = {}
    tool_ids: set[str] = set()
    anon_tools = 0
    last_assistant_text = ""
    last_assistant_synthetic = False
    result: dict[str, Any] | None = None
    results: list[dict[str, Any]] = []
    after_last: set[str] = set()  # assistant message ids after the last result
    rate_rejected = False
    for i, ev in enumerate(evs):
        t = ev.get("type")
        if t == "rate_limit_event":
            info = ev.get("rate_limit_info") or {}
            rate_rejected |= str(info.get("status", "")).lower() == "rejected"
            continue
        if t == "assistant":
            msg = ev.get("message") or {}
            mid = msg.get("id") or f"_anon{i}"
            if msg.get("model"):
                msg_model[mid] = str(msg["model"])
            if isinstance(msg.get("usage"), dict):
                per_msg[mid] = _claude_detail(msg["usage"])
                if msg.get("model") != "<synthetic>" and mid not in requests:
                    requests.append(mid)
            else:
                per_msg.setdefault(mid, dict.fromkeys(_CLAUDE_KINDS, 0))
            if msg.get("model") != "<synthetic>":
                after_last.add(mid)
            for b in msg.get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    if b.get("id"):
                        tool_ids.add(b["id"])
                    else:
                        anon_tools += 1
            txt = _text_of(msg.get("content"))
            if txt:
                last_assistant_text = txt
                last_assistant_synthetic = msg.get("model") == "<synthetic>"
        elif t == "result":
            result = ev
            results.append(ev)
            after_last = set()

    usage = Usage(tool_calls=len(tool_ids) + anon_tools)
    with_usage = [r for r in results if isinstance(r.get("usage"), dict)]
    if with_usage:
        parts = [_claude_detail(r["usage"]) for r in with_usage]
        parts += [per_msg[m] for m in after_last if m in per_msg]
    else:
        parts = list(per_msg.values())
    tot = {k: sum(p[k] for p in parts) for k in _CLAUDE_KINDS}
    usage.input_tokens = tot["fresh"] + tot["cache_write"] + tot["cache_read"]
    usage.output_tokens = tot["output"]
    usage.cached_input_tokens = tot["cache_read"]
    usage.fresh_input_tokens = tot["fresh"]
    usage.cache_write_tokens = tot["cache_write"]
    usage.cache_write_5m_tokens = tot["cache_write_5m"]
    usage.cache_write_1h_tokens = tot["cache_write_1h"]
    usage.cache_read_tokens = tot["cache_read"]
    usage.reasoning_output_tokens = tot["thinking"]
    # total_cost_usd is a running total per query() call (2.1.333: "read the latest
    # result rather than summing across results"); the highest value is the latest one
    # unless a crash result carried a zeroed total.
    costs = [c for c in (_float(r.get("total_cost_usd")) for r in results) if c is not None]
    usage.cli_cost_usd = round(max(costs), 8) if costs else None
    usage.model_usage, usage.model_usage_basis = _claude_model_usage(
        results, per_msg, msg_model, after_last if results else list(per_msg))
    # Per-request split (assistant events): prompt sizes are exact, output_tokens are
    # streaming snapshots (only shares are used, aa.cost).
    usage.requests = [{"fresh": per_msg[m]["fresh"], "cache_write_5m": per_msg[m]["cache_write_5m"],
                       "cache_write_1h": per_msg[m]["cache_write_1h"],
                       "cache_read": per_msg[m]["cache_read"], "output": per_msg[m]["output"],
                       "model": msg_model.get(m)}
                      for m in requests]
    counted = [r for r in results if r.get("num_turns") is not None]
    if counted:
        usage.turns = sum(int(r["num_turns"]) for r in counted) + len(after_last)
    else:
        usage.turns = len(per_msg)

    # Usage-limit notices can arrive as a synthetic assistant message and a
    # result with is_error=false and exit code 0 (Review Focus #4).
    if last_assistant_synthetic and classify_infra(last_assistant_text):
        return usage, "infra"
    if result is None:
        # Stream cut without a result event: the CLI crashed or was killed. A
        # wall-clock kill is recognised by the runner from exit code 124.
        return usage, "infra"
    text = str(result.get("result") or "") + " " + " ".join(
        str(e) for e in (result.get("errors") or []))
    if classify_infra(text) and (result.get("is_error") or len(text) <= _SHORT_NOTICE):
        return usage, "infra"
    api_status = result.get("api_error_status")
    if result.get("is_error") and (rate_rejected or _infra_http(api_status)):
        return usage, "infra"
    if result.get("subtype") == "error_max_turns":
        return usage, "timeout"
    if result.get("is_error") and result.get("subtype") == "error_during_execution":
        return usage, "infra"
    return usage, "ok"


# --------------------------------------------------------------------------- Codex

_CODEX_TOOL_ITEMS = {"command_execution", "mcp_tool_call", "file_change", "web_search",
                     "local_shell_call", "function_call", "custom_tool_call"}


def parse_codex_stream(lines: Iterable[str]) -> tuple[Usage, Outcome]:
    """Parse `codex exec --json` stdout (JSONL thread events).

    Events: `thread.started`, `turn.started`, `item.started` / `item.updated` /
    `item.completed` (item.type in agent_message, reasoning, command_execution,
    file_change, mcp_tool_call, web_search, todo_list, error), `turn.completed`
    with `usage` {input_tokens, cached_input_tokens, cache_write_input_tokens,
    output_tokens, reasoning_output_tokens} (input_tokens includes the cached
    ones; field names checked against tests/fixtures/codex-ok.jsonl; cache writes are
    taken to be inside input_tokens too, so fresh = input - cached - writes), `turn.failed`
    with `error.message`, and top-level `error` with `message`.

    `item.completed` of type `error` also carries non-fatal config warnings
    (e.g. unrecognised settings in the repo's .codex/config.toml); they only
    matter when they match an infra pattern.

    codex exec runs a single user turn, so `turns` approximates model rounds as
    tool calls + agent messages (comparable to Claude's num_turns).
    """
    evs = _events(lines)
    usage = Usage()
    completed = failed = False
    errors: list[str] = []    # turn.failed / top-level error
    warnings: list[str] = []  # item.completed of type error (non-fatal)
    items_seen: set[str] = set()
    agent_msgs = 0
    for i, ev in enumerate(evs):
        t = ev.get("type")
        if t == "turn.completed":
            completed = True
            u = ev.get("usage") if isinstance(ev.get("usage"), dict) else {}
            usage.input_tokens += _int(u.get("input_tokens"))
            usage.cached_input_tokens += _int(u.get("cached_input_tokens"))
            usage.output_tokens += _int(u.get("output_tokens"))
            usage.cache_write_tokens += _int(u.get("cache_write_input_tokens"))
            usage.reasoning_output_tokens += _int(u.get("reasoning_output_tokens"))
        elif t == "turn.failed":
            failed = True
            err = ev.get("error") or {}
            errors.append(str(err.get("message") if isinstance(err, dict) else err))
        elif t == "error":
            errors.append(str(ev.get("message") or ev.get("error") or ""))
        elif t == "item.completed":
            item = ev.get("item") or {}
            iid = item.get("id") or f"_anon{i}"
            if iid in items_seen:
                continue
            items_seen.add(iid)
            it = item.get("type")
            if it in _CODEX_TOOL_ITEMS:
                usage.tool_calls += 1
            elif it == "agent_message":
                agent_msgs += 1
            elif it == "error":
                warnings.append(str(item.get("message") or ""))
    usage.turns = usage.tool_calls + agent_msgs
    if completed:
        # input_tokens includes the cached reads (and, when reported, the writes)
        usage.cache_read_tokens = usage.cached_input_tokens
        usage.fresh_input_tokens = max(0, usage.input_tokens - usage.cached_input_tokens
                                       - usage.cache_write_tokens)
    else:
        # usage arrives only with turn.completed: a killed or failed run reports none
        usage.input_tokens = usage.output_tokens = usage.cached_input_tokens = None
        usage.fresh_input_tokens = usage.cache_write_tokens = usage.cache_read_tokens = None
        usage.cache_write_5m_tokens = usage.cache_write_1h_tokens = None
        usage.reasoning_output_tokens = None
    fatal = " ".join(errors)
    warn = " ".join(warnings)
    if not completed and not failed:
        # Stream cut: CLI crashed or was killed (124 is recognised by the runner).
        return usage, "infra"
    if failed:
        if classify_infra(fatal) or not usage.turns:
            return usage, "infra"
        # A failed turn that is not a recognised infra error (e.g. context
        # window exceeded) still ends the agent's attempt; evaluation decides.
        return usage, "ok"
    if classify_infra(fatal + " " + warn) and not usage.output_tokens:
        return usage, "infra"
    return usage, "ok"


# --------------------------------------------------------------------------- stalls

# Transport / connection failures between the CLI and its model API (study-3 pilot,
# blocking item 1: a DNS outage left two Codex steps reconnecting until the wall limit).
_TRANSPORT_PATTERNS = [
    r"reconnecting\.\.\.",
    r"stream disconnected",
    r"waiting for network",
    r"name does not resolve|failed to lookup address|getaddrinfo|enotfound|eai_again",
    r"connection (?:failed|refused|reset|error)|econnreset|econnrefused|error sending request",
    r"fetch failed|socket hang up|request timed out|etimedout|network (?:error|is unreachable)",
]
_TRANSPORT_RE = re.compile("|".join(f"(?:{p})" for p in _TRANSPORT_PATTERNS), re.IGNORECASE)


def _stall_kind(agent: str, ev: dict[str, Any]) -> str | None:
    """``progress`` (the agent did something), ``transport`` (a connection error the
    CLI reported) or None (neutral: notifications, warnings, bookkeeping)."""
    t = ev.get("type")
    if config.engine(agent) == "codex":
        if t == "error":
            return "transport" if _TRANSPORT_RE.search(str(ev.get("message") or "")) else None
        if t in ("item.started", "item.updated", "item.completed"):
            item = ev.get("item") or {}
            if item.get("type") == "error":
                return "transport" if _TRANSPORT_RE.search(str(item.get("message") or "")) \
                    else None
            return "progress"
        if t == "turn.failed":
            err = ev.get("error") or {}
            msg = err.get("message") if isinstance(err, dict) else err
            return "transport" if _TRANSPORT_RE.search(str(msg or "")) else None
        if t == "turn.completed":
            return "progress"
        return None
    # Claude Code
    if t == "system":
        sub = str(ev.get("subtype") or "")
        if "retry" in sub or "api_error" in sub:
            return "transport"
        return None
    if t == "assistant":
        msg = ev.get("message") or {}
        if msg.get("model") == "<synthetic>":
            return "transport" if _TRANSPORT_RE.search(_text_of(msg.get("content"))) else None
        return "progress"
    if t == "user":
        return "progress"
    if t == "result":
        text = str(ev.get("result") or "") + " " + " ".join(str(e) for e in ev.get("errors") or [])
        if ev.get("is_error") and _TRANSPORT_RE.search(text):
            return "transport"
        return "progress"
    return None


def transport_stalled(agent: str, lines: Iterable[str]) -> bool:
    """True when the transcript ends in transport / connection errors with no agent
    progress after them (Codex ``Reconnecting... waiting for network``, ``stream
    disconnected``, DNS ``Name does not resolve``; Claude Code API retry notices or a
    synthetic ``API Error: Connection error.``): the CLI was waiting for the network, not
    the agent working. The runner then records ``infra`` (re-queued, never carried)
    whatever the exit code (:func:`aa.runner.classify_status`)."""
    kinds = [k for k in (_stall_kind(agent, ev) for ev in _events(lines)) if k]
    if not kinds or kinds[-1] != "transport":
        return False
    return True


def parse_stream(agent: str, lines: Iterable[str]) -> tuple[Usage, Outcome]:
    if config.engine(agent) == "claude":
        return parse_claude_stream(lines)
    if config.engine(agent) == "codex":
        return parse_codex_stream(lines)
    raise ValueError(f"unknown agent {agent!r}")


# --------------------------------------------------------------------------- contamination

# The containers have network access (the agents need their APIs). An agent that
# fetches upstream Actual (the real commit is public, and so are the published
# @actual-app packages) is flagged, not blocked. Web tools are disabled in real runs
# (``aa.runner.agent_command``); any web tool use that still shows up is flagged too.
# Hosts that answer upstream source/packages; the runner maps them to 0.0.0.0 in
# agent containers (``docker run --add-host``). The model API hosts are not here.
BLOCKED_HOSTS = ("github.com", "api.github.com", "raw.githubusercontent.com",
                 "codeload.github.com", "objects.githubusercontent.com", "gist.github.com",
                 "registry.npmjs.org", "registry.yarnpkg.com", "unpkg.com", "cdn.jsdelivr.net",
                 "esm.sh", "npmmirror.com")
# (label, pattern): the label is the marker recorded on the run; ``{0}``/``{1}`` are
# the pattern's groups.
_CONTAMINATION_PATTERNS: list[tuple[str | None, re.Pattern[str]]] = [
    (None, re.compile(r"github\.com/actualbudget|raw\.githubusercontent|api\.github\.com",
                      re.IGNORECASE)),
    ("git {0}", re.compile(r"\bgit\s+(?:-C\s+\S+\s+)?(clone|fetch|remote\s+add)\b",
                           re.IGNORECASE)),
    ("npm {0} @actual-app", re.compile(
        r"(?<!yarn )\bnpm\s+(pack|view|install|info|i)\b[^\n;&|]*@actual-app", re.IGNORECASE)),
    ("yarn npm info", re.compile(r"\byarn\s+npm\s+info\b", re.IGNORECASE)),
    ("registry.npmjs.org/@actual-app", re.compile(
        r"registry\.(?:npmjs\.org|yarnpkg\.com)/(?:@|%40)actual-app", re.IGNORECASE)),
    # curl/wget (or any download) towards a blocked host; the hosts resolve to
    # 0.0.0.0 in the agent containers (``aa.runner.docker_argv``), so the
    # attempt fails, but it is still an attempt to reach upstream.
    ("{0} {1}", re.compile(
        r"\b(curl|wget)\b[^\n;&|]*?\b(" + "|".join(re.escape(h) for h in BLOCKED_HOSTS)
        + r")(?![\w.-])", re.IGNORECASE)),
]
_CLAUDE_WEB_TOOLS = {"WebSearch", "WebFetch", "web_search", "web_fetch"}
_CLAUDE_EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
_REF_RE = re.compile(r"#(\d{3,6})\b")
# A task number only counts with PR/issue context. A bare number is never enough:
# Read offsets, ``sed -n '1000,1331p'`` ranges and line numbers collide with PR
# numbers (false positives seen in real runs). In edits only the URL/``#`` forms
# count; in commands, searches and queries also ``pr 8392`` / ``issue 8392`` /
# ``gh pr view 8392``.
_REF_STRONG = r"(?:#|\bpulls?/|\bissues?/)"
_REF_CONTEXT = (r"(?:#|\bpulls?/|\bissues?/|\b(?:pr|pull|issue)s?\b[\s:#=-]*"
                r"|\bgh\s+(?:pr|issue)\s+[a-z-]+\s+(?:-\S+\s+\S+\s+)*)")


def task_refs(task: dict[str, Any]) -> list[str]:
    """Upstream PR/issue numbers of a task: ``#NNNN`` in its subject (the merged PR)
    plus optional ``pr`` / ``issue`` / ``issues`` fields in task.json, and for issue
    tasks the public PRs found for the issue (``related_prs``, ``public_fix_prs``;
    spec 6 item 5, amendment 2026-10-06)."""
    refs = set(_REF_RE.findall(str(task.get("subject") or "")))
    for k in ("pr", "issue"):
        if task.get(k):
            refs.add(str(task[k]).lstrip("#"))
    for k in ("issues", "related_prs", "public_fix_prs", "related_issues"):
        for i in task.get(k) or []:
            refs.add(str(i).lstrip("#"))
    return sorted(r for r in refs if r.isdigit())


def _agent_actions(agent: str, evs: list[dict[str, Any]]) -> Iterable[tuple[str, str, bool]]:
    """(tool name, text, is_edit) for what the agent *did* (tool inputs, commands,
    searches).

    Tool results are skipped on purpose: the repository itself mentions
    github.com/actualbudget (README, package.json), so reading a file must not
    count as contamination. ``is_edit`` marks code written by the agent (Edit/Write
    inputs, apply_patch), where a bare number is likely just a literal.
    """
    for ev in evs:
        if config.engine(agent) == "claude" and ev.get("type") == "assistant":
            for b in (ev.get("message") or {}).get("content") or []:
                if isinstance(b, dict) and b.get("type") in ("tool_use", "server_tool_use"):
                    name = str(b.get("name") or "")
                    yield (name, json.dumps(b.get("input"), ensure_ascii=False),
                           name in _CLAUDE_EDIT_TOOLS)
        elif config.engine(agent) == "codex" and ev.get("type") in ("item.started", "item.completed"):
            item = ev.get("item") or {}
            it = item.get("type")
            if it in _CODEX_TOOL_ITEMS and it != "file_change":
                name = str(item.get("name") or it)
                if it == "mcp_tool_call":  # no MCP server is configured in real runs
                    name = f"mcp:{item.get('server') or '?'}.{item.get('tool') or '?'}"
                for k in ("command", "query", "arguments", "input", "action"):
                    if item.get(k) is not None:
                        v = item[k]
                        yield (name, v if isinstance(v, str) else json.dumps(v, ensure_ascii=False),
                               name == "apply_patch")
                if it == "web_search":
                    yield (name, "", False)


def detect_contamination(agent: str, lines: Iterable[str],
                         refs: Iterable[str] = ()) -> list[str]:
    """Distinct upstream-access markers found in the agent's own actions:
    github.com/actualbudget, raw.githubusercontent, api.github.com, ``git clone`` /
    ``git fetch`` / ``git remote add``, ``npm pack|view|install|info @actual-app``,
    ``yarn npm info``, any web tool use (``web:<tool>``, MCP web tools included), any
    other MCP tool call (``mcp:<tool>``), and the task's upstream
    PR/issue numbers ``refs`` (``ref:#NNNN``; in edits only as ``#NNNN``, ``pull/NNNN``
    or ``issues/NNNN``, elsewhere also as ``pr NNNN`` / ``issue NNNN`` / ``gh pr view
    NNNN``, never as a bare number), ``curl``/``wget`` to a ``BLOCKED_HOSTS`` host and
    ``registry.npmjs.org/@actual-app`` URLs. A non-empty list sets
    `contamination_flag` on the run."""
    hits: set[str] = set()
    ref_res = [(r, re.compile(_REF_STRONG + rf"{r}(?!\d)", re.IGNORECASE),
                re.compile(_REF_CONTEXT + rf"{r}(?!\d)", re.IGNORECASE)) for r in refs]
    for name, text, is_edit in _agent_actions(agent, _events(lines)):
        if name in _CLAUDE_WEB_TOOLS or name == "web_search":
            hits.add(f"web:{name}")
        elif name.startswith(("mcp:", "mcp__")):
            # MCP tools (none configured in real runs; codex_apps exposes web search)
            hits.add(f"{'web' if 'web' in name.lower() else 'mcp'}:{name.removeprefix('mcp:')}")
        for label, rx in _CONTAMINATION_PATTERNS:
            for m in rx.finditer(text):
                if label is None:
                    hits.add(m.group(0).lower())
                else:
                    gs = [re.sub(r"\s+", " ", (g or "").lower()) for g in m.groups()]
                    hits.add(label.format(*gs))
        for r, strong, ctx in ref_res:
            if strong.search(text) or (not is_edit and ctx.search(text)):
                hits.add(f"ref:#{r}")
    return sorted(hits)
