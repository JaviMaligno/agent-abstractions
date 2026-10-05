"""Agent transcript parsers and outcome classification.

Token accounting is normalised across agents:
  input_tokens         all prompt tokens, cached ones included
  cached_input_tokens  the cached subset (Claude: cache reads; Codex: cached_input_tokens)
  output_tokens        completion tokens (Codex: reasoning tokens are part of output)
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Literal

Outcome = Literal["ok", "timeout", "infra"]


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cached_input_tokens: int = 0
    turns: int = 0
    tool_calls: int = 0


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


# --------------------------------------------------------------------------- Claude

def _claude_usage_fields(u: dict[str, Any]) -> tuple[int, int, int]:
    fresh = int(u.get("input_tokens") or 0)
    created = int(u.get("cache_creation_input_tokens") or 0)
    read = int(u.get("cache_read_input_tokens") or 0)
    return fresh + created + read, int(u.get("output_tokens") or 0), read


def parse_claude_stream(lines: Iterable[str]) -> tuple[Usage, Outcome]:
    """Parse `claude -p --output-format stream-json --verbose` stdout.

    Events: `system` (init), `assistant` (message with content blocks + usage),
    `user` (tool results), and a final `result` with `subtype`, `is_error`,
    `num_turns`, `result` text and aggregate `usage`. One API message can be
    streamed as several `assistant` events sharing `message.id` and repeating
    its usage, so per-message usage is de-duplicated by id.
    """
    evs = _events(lines)
    per_msg: dict[str, tuple[int, int, int]] = {}
    tool_ids: set[str] = set()
    anon_tools = 0
    last_assistant_text = ""
    last_assistant_synthetic = False
    result: dict[str, Any] | None = None
    for i, ev in enumerate(evs):
        t = ev.get("type")
        if t == "assistant":
            msg = ev.get("message") or {}
            mid = msg.get("id") or f"_anon{i}"
            if isinstance(msg.get("usage"), dict):
                per_msg[mid] = _claude_usage_fields(msg["usage"])
            else:
                per_msg.setdefault(mid, (0, 0, 0))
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

    usage = Usage(tool_calls=len(tool_ids) + anon_tools)
    if result is not None and isinstance(result.get("usage"), dict):
        usage.input_tokens, usage.output_tokens, usage.cached_input_tokens = \
            _claude_usage_fields(result["usage"])
    else:
        usage.input_tokens = sum(v[0] for v in per_msg.values())
        usage.output_tokens = sum(v[1] for v in per_msg.values())
        usage.cached_input_tokens = sum(v[2] for v in per_msg.values())
    if result is not None and result.get("num_turns") is not None:
        usage.turns = int(result["num_turns"])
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
    ones; field names checked against tests/fixtures/codex-ok.jsonl), `turn.failed`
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
            u = ev.get("usage") or {}
            usage.input_tokens += int(u.get("input_tokens") or 0)
            usage.cached_input_tokens += int(u.get("cached_input_tokens") or 0)
            usage.output_tokens += int(u.get("output_tokens") or 0)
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
    if classify_infra(fatal + " " + warn) and usage.output_tokens == 0:
        return usage, "infra"
    return usage, "ok"


def parse_stream(agent: str, lines: Iterable[str]) -> tuple[Usage, Outcome]:
    if agent == "claude":
        return parse_claude_stream(lines)
    if agent == "codex":
        return parse_codex_stream(lines)
    raise ValueError(f"unknown agent {agent!r}")
