"""Task miner (Task 6): candidate commits from Actual history, filters, materialisation.

Pipeline: ``list_candidates`` (git log on the base clone) -> ``filter_reason`` ->
``materialise`` (revert the commit on every variant tree, write ``tasks/<id>/``).

``mine`` and ``materialise`` refuse to run until the harness repo carries the
``aplus-frozen`` tag (spec 3, integrity rule 1: A+ is frozen before any task is
mined). ``preview`` only lists and filters candidates on the base clone; it never
looks at A+ and writes nothing under ``tasks/``, so it may run before the freeze.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from aa.config import CONDITIONS, LOOT, ROOT, TASKS, WORK

FROZEN_TAG = "aplus-frozen"
SINCE = "2024-10-01"

# Task 2, Step 1 inventory regexes (write sites and money helpers).
WRITE_RE = re.compile(r"db\.(update|insert|insertWithUUID|delete_|insertWithSchema|updateWithSchema)\(")
RAW_SQL_WRITE_RE = re.compile(r"runQuery\(\s*['`](INSERT|UPDATE|DELETE)")
MONEY_RE = re.compile(r"\b(amountToInteger|integerToAmount)\(")
PROTECTED_RES = (WRITE_RE, RAW_SQL_WRITE_RE, MONEY_RE)

TEST_FILE_RE = re.compile(r"\.(test|spec)\.[cm]?[jt]sx?$|(^|/)__tests__/")
# Files whose change would make the per-variant image (node_modules, schema) stale.
DEPS_RE = re.compile(r"(^|/)(package\.json|yarn\.lock|\.yarnrc\.yml|\.nvmrc)$|(^|/)\.yarn/|(^|/)migrations/")

_DIFF_GIT_RE = re.compile(r"^diff --git a/(.*) b/(.*)$")
_REC, _HDR_END, _FLD = "\x1e", "\x1d", "\x1f"


@dataclass
class Candidate:
    sha: str
    date: str  # YYYY-MM-DD (author date)
    subject: str
    files: list[str]  # every file the commit touches (not only loot-core/src)
    test_files: list[str]  # loot-core test files touched by the commit
    ai_label: bool
    protected_hits: int = 0  # changed non-test lines matching PROTECTED_RES


@dataclass(frozen=True)
class DropReason:
    reason: str


TaskDir = Path


@dataclass
class Task:
    id: str
    sha: str
    date: str
    subject: str
    hidden_tests: list[str]
    touched_files: list[str]
    statement_path: str
    per_condition: dict[str, dict[str, str]]
    selected: bool = False
    dir: Path = field(default_factory=Path)


# --- pure helpers ---------------------------------------------------------------

def is_test_file(path: str) -> bool:
    return bool(TEST_FILE_RE.search(path))


def touches_deps(path: str) -> bool:
    return bool(DEPS_RE.search(path))


def filter_reason(c: Candidate) -> str | None:
    """First filter that drops ``c`` (spec 4, applied in this order), or None."""
    if c.ai_label:
        return "ai_label"
    if any(touches_deps(f) for f in c.files):
        return "touches_deps"
    if not c.test_files:
        return "no_tests"
    if c.protected_hits <= 0:
        return "no_protected_sites"
    return None


def parse_patch(patch: str) -> tuple[list[str], int]:
    """(files in order of appearance, protected hits on changed non-test lines).

    Hunk lines are only read after an ``@@`` header, so a removed line that starts
    with ``--`` (e.g. a SQL comment) is not mistaken for a ``---`` file header.
    """
    files: list[str] = []
    hits = 0
    in_hunk = False
    counting = False
    for line in patch.splitlines():
        m = _DIFF_GIT_RE.match(line)
        if m:
            in_hunk = False
            a, b = m.group(1), m.group(2)
            for p in (a, b):
                if p not in files:
                    files.append(p)
            counting = not is_test_file(b)
            continue
        if line.startswith("@@"):
            in_hunk = True
            continue
        if in_hunk and counting and line[:1] in "+-" and line:
            body = line[1:]
            if any(r.search(body) for r in PROTECTED_RES):
                hits += 1
    return files, hits


def _sort(cands: list[Candidate]) -> list[Candidate]:
    """2026 commits first, then newer first."""
    cands = sorted(cands, key=lambda c: (c.date, c.sha), reverse=True)
    return sorted(cands, key=lambda c: not c.date.startswith("2026"))


# --- git ------------------------------------------------------------------------

def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    # surrogateescape: diffs may contain non-UTF-8 bytes (e.g. windows-1252 test
    # fixtures); they must round-trip byte-exactly into the revert patches.
    return subprocess.run(["git", *args], cwd=cwd, check=check, capture_output=True,
                          encoding="utf-8", errors="surrogateescape")


def _assert_frozen() -> None:
    r = _git(ROOT, "rev-parse", "-q", "--verify", f"refs/tags/{FROZEN_TAG}", check=False)
    if r.returncode != 0:
        raise RuntimeError(f"git tag {FROZEN_TAG!r} not found in {ROOT}: A+ must be frozen "
                           "(Tasks 2-4) before any task is mined or materialised")


def _base(base: Path | None) -> Path:
    if base is not None:
        return base
    from aa.substrate import fetch_base
    return fetch_base()


_NO_GC = ("-c", "gc.auto=0", "-c", "maintenance.auto=false")
_NULL_OID = "0" * 40


def _log_args(since: str) -> list[str]:
    return [f"--since={since}", "--no-merges", "--full-diff", "--", f"{LOOT}/src"]


def prefetch_blobs(base: Path, since: str = SINCE) -> int:
    """Fetch, in one batch, the blobs the candidate diffs need; returns how many.

    The base clone is blob-filtered. Letting ``git log -p`` fetch blobs lazily
    means one fetch (and one auto-gc) per blob, which races and dies with
    "in the commit graph file but not in the object database". Blob ids come
    from ``--raw`` (no blob content needed); missing ones are listed without
    triggering lazy fetches and fetched with a single ``--stdin`` request.
    """
    raw = _git(base, "log", "--format=", "--raw", "--no-abbrev", *_log_args(since)).stdout
    oids = sorted({o for line in raw.splitlines() if line.startswith(":")
                   for o in line.split()[2:4] if o != _NULL_OID})
    if not oids:
        return 0
    chk = subprocess.run(["git", "cat-file", "--batch-check=%(objectname)"], cwd=base,
                         input="\n".join(oids) + "\n", capture_output=True, text=True,
                         check=True, env={**os.environ, "GIT_NO_LAZY_FETCH": "1"})
    missing = [ln.split()[0] for ln in chk.stdout.splitlines() if ln.endswith(" missing")]
    if missing:
        subprocess.run(["git", *_NO_GC, "-c", "fetch.negotiationAlgorithm=noop", "fetch", "origin",
                        "--no-tags", "--no-write-fetch-head", "--recurse-submodules=no",
                        "--filter=blob:none", "--stdin"], cwd=base, input="\n".join(missing) + "\n",
                       capture_output=True, text=True, check=True)
    return len(missing)


def list_candidates(base: Path, since: str = SINCE) -> list[Candidate]:
    """Non-merge commits since ``since`` touching ``packages/loot-core/src``.

    One ``git log -p -U0 --full-diff`` pass: ``--full-diff`` makes the patch (and so
    ``files``) cover the whole commit, so a ``package.json`` touched alongside
    loot-core sources is seen by the ``touches_deps`` filter.
    """
    prefetch_blobs(base, since)
    fmt = f"{_REC}%H{_FLD}%ad{_FLD}%s{_FLD}%B{_HDR_END}"
    out = _git(base, *_NO_GC, "log", "--date=short", f"--format={fmt}", "-p", "-U0",
               "--no-color", "--no-ext-diff", *_log_args(since)).stdout
    cands = []
    for rec in out.split(_REC)[1:]:
        hdr, _, patch = rec.partition(_HDR_END)
        sha, date, subject, body = hdr.split(_FLD, 3)
        files, hits = parse_patch(patch)
        cands.append(Candidate(
            sha=sha, date=date, subject=subject, files=files,
            test_files=[f for f in files if is_test_file(f) and f.startswith(f"{LOOT}/")],
            ai_label="[AI]" in subject or "[AI]" in body,
            protected_hits=hits,
        ))
    return _sort(cands)


def mine(since: str = SINCE, base: Path | None = None) -> list[Candidate]:
    """All candidates (unfiltered, sorted). Requires the ``aplus-frozen`` tag."""
    _assert_frozen()
    return list_candidates(_base(base), since)


def preview(since: str = SINCE, base: Path | None = None) -> Counter:
    """Read-only: counts per drop reason (``ok`` = survives the static filters).

    Does not need A+ and writes nothing under ``tasks/`` (git may lazily fetch
    missing blobs into the blob-filtered base clone).
    """
    return Counter(filter_reason(c) or "ok" for c in list_candidates(_base(base), since))


# --- materialisation --------------------------------------------------------------

def task_id(c: Candidate) -> str:
    return c.sha[:10]


def _revert_on(variant: Path, base: Path, patch: Path, cond: str) -> str | DropReason:
    """Apply the reverse patch 3-way on a throwaway clone of ``variant``.

    Returns ``git diff`` of the reverted tree vs the variant, or a DropReason.
    The base clone's object store is added as an alternate so the 3-way merge
    finds the commit's blobs (variants are history-less single-commit repos).
    """
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "t"
        _git(Path(tmp), "clone", "-q", "--shared", str(variant), str(work))
        alt = work / ".git" / "objects" / "info" / "alternates"
        base_objects = Path(_git(base, "rev-parse", "--path-format=absolute",
                                 "--git-common-dir").stdout.strip()) / "objects"
        alt.write_text(alt.read_text() + f"{base_objects}\n")
        r = _git(work, "apply", "--3way", "--index", "--whitespace=nowarn", str(patch), check=False)
        unmerged = _git(work, "diff", "--name-only", "--diff-filter=U").stdout.strip()
        if r.returncode != 0 or unmerged:
            return DropReason(f"revert_conflict:{cond}")
        changed = _git(work, "diff", "--cached", "--name-only", "HEAD").stdout.split()
        if not [f for f in changed if not is_test_file(f)]:
            return DropReason(f"empty_revert:{cond}")
        return _git(work, "diff", "--cached", "--binary", "HEAD").stdout


def materialise(c: Candidate, *, base: Path | None = None, variants: Path | None = None,
                out: Path | None = None, conds: tuple[str, ...] = CONDITIONS) -> TaskDir | DropReason:
    """Write ``tasks/<id>/`` (task.json + revert.<cond>.patch) or return why it was dropped.

    The start tree of each condition = variant + full revert of the commit (test
    files included, so the agent never sees the hidden tests). Hidden tests = the
    commit's test files as they exist at base. Nothing is written unless every
    condition reverts cleanly.
    """
    _assert_frozen()
    base = _base(base)
    variants = variants or WORK / "variants"
    out = out or TASKS
    hidden = [f for f in c.test_files
              if _git(base, "cat-file", "-e", f"HEAD:{f}", check=False).returncode == 0]
    if not hidden:
        return DropReason("no_tests_at_base")
    reverse = _git(base, "diff", "--binary", "--full-index", c.sha, f"{c.sha}^").stdout
    patches: dict[str, str] = {}
    with tempfile.TemporaryDirectory() as tmp:
        pf = Path(tmp) / "reverse.patch"
        pf.write_text(reverse, encoding="utf-8", errors="surrogateescape")
        for cond in conds:
            vt = variants / cond
            if not vt.exists():
                from aa.substrate import build_variant
                vt = build_variant(cond)
            res = _revert_on(vt, base, pf, cond)
            if isinstance(res, DropReason):
                return res
            patches[cond] = res
    d = out / task_id(c)
    d.mkdir(parents=True, exist_ok=True)
    for cond, p in patches.items():
        (d / f"revert.{cond}.patch").write_text(p, encoding="utf-8", errors="surrogateescape")
    meta = {
        "id": task_id(c), "sha": c.sha, "date": c.date, "subject": c.subject,
        "hidden_tests": hidden,
        "touched_files": [f for f in c.files if not is_test_file(f)],
        "statement_path": "statement.md",
        "per_condition": {cond: {"revert_patch": f"revert.{cond}.patch"} for cond in patches},
        "selected": False,
    }
    (d / "task.json").write_text(json.dumps(meta, indent=2) + "\n")
    return d


def load_tasks(selected_only: bool = True, root: Path | None = None) -> list[Task]:
    root = root or TASKS
    out = []
    for tj in sorted(root.glob("*/task.json")):
        meta = json.loads(tj.read_text())
        t = Task(**{k: meta[k] for k in ("id", "sha", "date", "subject", "hidden_tests",
                                          "touched_files", "statement_path", "per_condition")},
                 selected=bool(meta.get("selected", False)), dir=tj.parent)
        if t.selected or not selected_only:
            out.append(t)
    return out
