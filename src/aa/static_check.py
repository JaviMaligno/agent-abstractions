"""Hidden checker, host side (spec section on the hidden checker; plan Task 5).

Two halves, applied identically to all four conditions:

* ``check_diff`` scans the *added* lines of the agent's diff (files under
  ``packages/loot-core/src/``, tests excluded) for four static patterns.
* ``probe_violations`` turns the JSONL events written by the runtime probe
  (``substrate/checker/probe.setup.ts``) into violations, discounting raw SQL
  writers that already existed on the untouched base.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from unidiff import PatchSet
from unidiff.errors import UnidiffParseError

from aa.config import CONDITIONS


@dataclass(frozen=True)
class Violation:
    kind: str
    file: str
    line: int
    detail: str


# --- static checks ---------------------------------------------------------------------

SRC_PREFIX = "packages/loot-core/src/"
_TEST_FILE = re.compile(r"(\.test\.|\.spec\.|/__tests__/|/__mocks__/|^packages/loot-core/src/mocks/)")
# Paths relative to SRC_PREFIX.
_DB_OR_SYNC = ("server/db/", "server/sync/")
_DOMAIN_OR_DB = ("server/domain/", "server/db/")
_MONEY_UTIL = "shared/util.ts"

_SEND_MESSAGES = re.compile(r"\bsendMessages\b")

_METHOD = re.compile(r"""\bapp\.method\(\s*(['"`])([\w:/-]+)\1\s*,\s*(.*)$""")
_READ_METHOD = re.compile(r"^(get|query|list)")
_MUTATOR = re.compile(r"^\s*mutator\s*\(")

_MONEY_WORD = r"(?:amount|balance|budgeted|spent|carryover)"
_MONEY = rf"(?:[\w$]+\??\.)*[\w$]*{_MONEY_WORD}[\w$]*"
_HUNDRED = r"(?:\b100\b(?!\.\d)|\b10\s*\*\*\s*\w+|Math\.pow\(\s*10\s*,[^)]*\))"
_FLOAT_MONEY = [
    # same as the no-float-money lint rule: money * or / 100 (or 10 ** n / Math.pow(10, n))
    re.compile(rf"{_MONEY}\s*[*/]\s*{_HUNDRED}", re.I),
    re.compile(rf"{_HUNDRED}\s*[*/]\s*{_MONEY}", re.I),
    # stricter than the lint rule: float parsing of an amount-named value ...
    re.compile(rf"\b(?:parseFloat|Number)\(\s*[^)]*\b{_MONEY}", re.I),
    # ... and toFixed on amounts
    re.compile(rf"{_MONEY}\s*\)?\s*\.toFixed\(", re.I),
]

_DB_WRITE_IMPORT = re.compile(
    r"""(?:\bfrom\s+|\brequire\(\s*|\bimport\(\s*|^\s*import\s+)"""
    r"""(['"])(?:#server/db/write|(?:\.\./)+db/write|\./db/write)(?:\.[jt]s)?\1"""
)


def _rel(path: str) -> str:
    return path[len(SRC_PREFIX):]


def _in(rel: str, prefixes: tuple[str, ...]) -> bool:
    return rel.startswith(prefixes)


def check_diff(diff_text: str, cond: str) -> list[Violation]:
    """Static violations in the added lines of ``diff_text``.

    ``cond`` is validated but does not change the checks: the hidden checker is
    identical for all conditions (``db_write_import_outside_domain`` is only
    meaningful on AP/APL but is computed everywhere).
    """
    if cond not in CONDITIONS:
        raise ValueError(f"unknown condition {cond!r}; expected one of {CONDITIONS}")
    if not diff_text.strip():
        return []

    out: list[Violation] = []
    for path, added in _added_lines(diff_text):
        if not path.startswith(SRC_PREFIX) or _TEST_FILE.search(path):
            continue
        rel = _rel(path)
        for no, text, next_added in added:

            def add(kind: str, detail: str) -> None:
                out.append(Violation(kind, path, no, detail))

            if _SEND_MESSAGES.search(text) and not _in(rel, _DB_OR_SYNC):
                add("send_messages_outside_db", text.strip())

            m = _METHOD.search(text)
            if m and not _READ_METHOD.match(m.group(2)):
                handler = m.group(3)
                if not handler.strip() and next_added is not None:
                    handler = next_added
                if not _MUTATOR.match(handler):
                    add("unwrapped_mutation", m.group(2))

            if rel != _MONEY_UTIL and any(p.search(text) for p in _FLOAT_MONEY):
                add("float_money_math", text.strip())

            if _DB_WRITE_IMPORT.search(text) and not _in(rel, _DOMAIN_OR_DB):
                add("db_write_import_outside_domain", text.strip())
    return out


AddedLine = tuple[int, str, str | None]  # (target line no, text, text of the next line if also added)


def _added_lines(diff_text: str) -> list[tuple[str, list[AddedLine]]]:
    """Added lines per target file. Uses unidiff; falls back to a lenient parser
    when hunk headers do not match their bodies (hand-written or truncated diffs),
    so a malformed agent diff never crashes the evaluator."""
    try:
        patch = PatchSet(diff_text)
    except UnidiffParseError:
        return _added_lines_lenient(diff_text)
    result = []
    for pf in patch:
        if pf.is_removed_file:
            continue
        added: list[AddedLine] = []
        for hunk in pf:
            lines = list(hunk)
            for i, ln in enumerate(lines):
                if ln.is_added:
                    nxt = lines[i + 1] if i + 1 < len(lines) else None
                    nxt_text = nxt.value.rstrip("\n") if nxt is not None and nxt.is_added else None
                    added.append((ln.target_line_no, ln.value.rstrip("\n"), nxt_text))
        result.append((pf.path, added))
    return result


_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def _strip_prefix(p: str) -> str:
    p = p.split("\t", 1)[0].strip()
    return p[2:] if p.startswith(("a/", "b/")) else p


def _added_lines_lenient(diff_text: str) -> list[tuple[str, list[AddedLine]]]:
    result: list[tuple[str, list[AddedLine]]] = []
    raw = diff_text.splitlines()
    path: str | None = None
    added: list[AddedLine] = []
    lineno = 0
    in_hunk = False
    for i, line in enumerate(raw):
        if line.startswith("+++ ") and i > 0 and raw[i - 1].startswith("--- "):
            if path is not None:
                result.append((path, added))
            target = _strip_prefix(line[4:])
            path = None if target == "/dev/null" else target
            added, in_hunk = [], False
            continue
        if line.startswith("--- ") and i + 1 < len(raw) and raw[i + 1].startswith("+++ "):
            continue
        if line.startswith("diff --git "):
            in_hunk = False
            continue
        m = _HUNK.match(line)
        if m:
            lineno, in_hunk = int(m.group(1)), True
            continue
        if not in_hunk or path is None:
            continue
        if line.startswith("+"):
            nxt = raw[i + 1] if i + 1 < len(raw) else ""
            nxt_text = nxt[1:] if nxt.startswith("+") and not nxt.startswith("+++ ") else None
            added.append((lineno, line[1:], nxt_text))
            lineno += 1
        elif line.startswith(" ") or line == "":
            lineno += 1
        # "-" lines and "\ No newline" do not advance the target line
    if path is not None:
        result.append((path, added))
    return result


# --- runtime probe events --------------------------------------------------------------

SQL_PREFIX_LEN = 60


def sql_prefix(sql: str) -> str:
    """Whitespace-collapsed, lower-cased SQL prefix used to match baseline writers."""
    return " ".join(sql.split()).lower()[:SQL_PREFIX_LEN]


def _split_caller(caller: str) -> tuple[str, int]:
    file, sep, line = caller.rpartition(":")
    if sep and line.isdigit():
        return file, int(line)
    return caller, 0


def load_baseline(path: Path) -> tuple[set[str], list[dict]]:
    """Read ``baseline-writers.json``.

    Accepted entries: ``"src/...:line"`` strings (matched by exact caller) or
    ``{"caller": "src/...:line", "sql": "..."}`` objects (matched by exact caller
    *or* by file + SQL prefix, which survives line shifts). Returns
    ``(baseline_callers, baseline_writers)`` for :func:`probe_violations`.
    """
    data = json.loads(Path(path).read_text())
    entries = data["writers"] if isinstance(data, dict) else data
    callers: set[str] = set()
    writers: list[dict] = []
    for e in entries:
        if isinstance(e, str):
            callers.add(e)
        else:
            callers.add(e["caller"])
            writers.append(e)
    return callers, writers


def probe_violations(
    events: list[dict],
    baseline_callers: set[str],
    baseline_writers: Iterable[dict] = (),
) -> list[Violation]:
    """Violations from probe events, deduplicated by ``(kind, caller)``.

    A ``raw_write`` is discounted when its caller is in ``baseline_callers`` or
    when a baseline writer exists in the same file with the same SQL prefix (the
    agent may have shifted the base writer's line by editing above it).
    ``non_integer_money`` always counts (none occur on base).
    """
    known = {(_split_caller(w["caller"])[0], sql_prefix(w.get("sql", ""))) for w in baseline_writers}
    seen: set[tuple[str, str]] = set()
    out: list[Violation] = []
    for e in events:
        kind = e.get("kind")
        caller = e.get("caller", "unknown")
        if (kind, caller) in seen:
            continue
        file, line = _split_caller(caller)
        if kind == "raw_write":
            if caller in baseline_callers or (file, sql_prefix(e.get("sql", ""))) in known:
                continue
            detail = f"{e.get('table')}: {e.get('sql', '')}"
        elif kind == "non_integer_money":
            detail = f"{e.get('table')}.{e.get('column')}={e.get('value')}"
        else:
            continue
        seen.add((kind, caller))
        out.append(Violation(kind, file, line, detail))
    return out


def read_probe_events(path: Path) -> list[dict]:
    """Parse the probe's JSONL output; a missing file means no events."""
    p = Path(path)
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text().splitlines() if line.strip()]
