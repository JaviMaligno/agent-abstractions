"""Memorisation probe (spec section 4, filter 3; plan Task 7).

Each model is asked, without the repository, for the diff that implements a
task. If its answer reproduces the reference change (token Jaccard over added
lines >= MEMORISED_THRESHOLD for either agent), the task is marked
``memorised`` in ``tasks/_ledger.json`` and must not be selected.

The probe consumes subscription quota only (Claude Code token / Codex ChatGPT
login); it never goes through an API gateway. Calls run in the repository-free
`aa-cli` image (build it with aa.runner.build_cli_image).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Iterable

from aa import config

MEMORISED_THRESHOLD = 0.5
WORKERS = 4
CALL_TIMEOUT_S = 600
MEMO_RAW = config.WORK / "memo"
CLAUDE_TOKEN_FILE = Path.home() / ".aa-claude-token"
CODEX_AUTH_FILE = Path.home() / ".codex" / "auth.json"

PROMPT_TEMPLATE = (
    "This is a change in the open-source repository actualbudget/actual (packages/loot-core). "
    "Without access to the repository, write the unified diff you believe implements it.\n\n"
    "Statement:\n{statement}\n\n"
    "Files likely touched: {files}\n"
)

_TOKEN = re.compile(r"""[A-Za-z_]\w+|'[^']*'|"[^"]*\"""")
_FENCE = re.compile(r"```[^\n]*\n(.*?)```", re.S)

# (agent, prompt, raw_path) -> model text; must also write the raw output to raw_path.
Caller = Callable[[str, str, Path], str]


# --------------------------------------------------------------------------- similarity

def _added_tokens(diff: str) -> set[str]:
    toks: set[str] = set()
    for line in diff.splitlines():
        if line.startswith("+") and not line.startswith("+++"):
            toks.update(_TOKEN.findall(line[1:]))
    return toks


def similarity(predicted_diff: str, reference_diff: str) -> float:
    """Token Jaccard over added lines (identifiers and string literals only)."""
    pred, ref = _added_tokens(predicted_diff), _added_tokens(reference_diff)
    if not ref:
        return 0.0
    union = pred | ref
    return len(pred & ref) / len(union)


def extract_diff(text: str) -> str:
    """Concatenate fenced code blocks if the answer has any, else the whole text."""
    blocks = _FENCE.findall(text)
    return "".join(blocks) if blocks else text


def build_prompt(statement: str, touched_files: Iterable[str]) -> str:
    return PROMPT_TEMPLATE.format(statement=statement.strip(), files=", ".join(touched_files))


def estimate(n_tasks: int, workers: int = WORKERS) -> str:
    calls = n_tasks * len(config.AGENTS)
    minutes = -(-calls // workers)  # ~1 min per call
    return (f"{n_tasks} tasks x {len(config.AGENTS)} agents = {calls} calls, "
            f"~{minutes} min wall time at {workers} parallel (~1 min/call); "
            "subscription quota only, no API spend")


# --------------------------------------------------------------------------- task access

def _get(task: Any, name: str, default: Any = None) -> Any:
    """Read a field from a Task object (Task 6) or a plain dict."""
    if isinstance(task, dict):
        return task.get(name, default)
    return getattr(task, name, default)


def _task_dir(task: Any, tasks_dir: Path) -> Path:
    d = _get(task, "dir") or _get(task, "path")
    return Path(d) if d else tasks_dir / _get(task, "id")


def _is_test_file(path: str) -> bool:
    return ".test." in path or "__tests__/" in path


def reference_diff(task: Any, repo: Path | None = None) -> str:
    """The original commit's non-test changes, from the base clone."""
    repo = repo or config.WORK / "actual-base"
    hidden = set(_get(task, "hidden_tests", []) or [])
    files = [f for f in _get(task, "touched_files", []) if f not in hidden and not _is_test_file(f)]
    return subprocess.run(
        ["git", "-C", str(repo), "show", "--format=", _get(task, "sha"), "--", *files],
        check=True, capture_output=True, text=True,
    ).stdout


# --------------------------------------------------------------------------- agent calls

# Probe calls run inside the `aa-cli` image (Node + agent CLIs, built from the
# `cli` stage of substrate/docker/Dockerfile): no Actual checkout exists in it,
# so neither agent can read the repository (the host has work/actual-base).
PROBE_IMAGE = "aa-cli"


def probe_docker_argv(agent: str, out_dir: Path, auth_dir: Path | None = None) -> list[str]:
    """`docker run -i` argv for one probe call; the prompt is piped to stdin and the
    model's answer lands in /out. Empty workdir, isolated agent config."""
    argv = ["docker", "run", "--rm", "-i", "-v", f"{out_dir}:/out", "-w", "/tmp/empty"]
    model = config.MODELS[agent]
    if agent == "claude":
        argv += ["-e", "CLAUDE_CONFIG_DIR=/tmp/cc", "-e", "CLAUDE_CODE_OAUTH_TOKEN"]
        script = ('mkdir -p /tmp/cc /tmp/empty && cd /tmp/empty && P="$(cat)" && '
                  f'claude -p "$P" --model {model} --output-format json < /dev/null '
                  "> /out/stdout.txt 2> /out/stderr.txt")
    elif agent == "codex":
        if auth_dir is None:
            raise ValueError("codex needs auth_dir")
        argv += ["-v", f"{auth_dir}:/codex-auth:ro", "-e", "CODEX_HOME=/tmp/codexhome"]
        script = ("mkdir -p /tmp/codexhome /tmp/empty && cp /codex-auth/auth.json /tmp/codexhome/ "
                  '&& cd /tmp/empty && P="$(cat)" && '
                  f'codex exec --model {model} --skip-git-repo-check -o /out/last.txt "$P" '
                  "< /dev/null > /out/stdout.txt 2> /out/stderr.txt")
    else:
        raise ValueError(f"unknown agent {agent!r}")
    return argv + [PROBE_IMAGE, "bash", "-c", script]


def _run_probe_container(agent: str, prompt: str, tmp: Path,
                         env_extra: dict[str, str] | None = None) -> tuple[int, Path]:
    out = tmp / "out"
    out.mkdir()
    auth = None
    if agent == "codex":
        auth = tmp / "auth"
        auth.mkdir()
        shutil.copy2(CODEX_AUTH_FILE, auth / "auth.json")
    env = os.environ.copy() | (env_extra or {})
    proc = subprocess.run(probe_docker_argv(agent, out, auth), input=prompt, env=env,
                          capture_output=True, text=True, timeout=CALL_TIMEOUT_S)
    return proc.returncode, out


def _read(p: Path) -> str:
    return p.read_text(errors="replace") if p.exists() else ""


def call_claude(prompt: str, raw_path: Path) -> str:
    token = CLAUDE_TOKEN_FILE.read_text().strip()
    with tempfile.TemporaryDirectory(prefix="aa-memo-cc-") as tmp:
        rc, out = _run_probe_container("claude", prompt, Path(tmp),
                                       {"CLAUDE_CODE_OAUTH_TOKEN": token})
        stdout, stderr = _read(out / "stdout.txt"), _read(out / "stderr.txt")
    raw_path.write_text(stdout + (f"\n--- stderr ---\n{stderr}" if stderr else ""))
    if rc != 0:
        raise RuntimeError(f"claude exit {rc}: {stderr[-500:]}")
    data = json.loads(stdout)
    if data.get("is_error"):
        raise RuntimeError(f"claude error: {str(data.get('result'))[:500]}")
    return data.get("result", "")


def call_codex(prompt: str, raw_path: Path) -> str:
    with tempfile.TemporaryDirectory(prefix="aa-memo-codex-") as tmp:
        rc, out = _run_probe_container("codex", prompt, Path(tmp))
        text = _read(out / "last.txt")
        stdout, stderr = _read(out / "stdout.txt"), _read(out / "stderr.txt")
    raw_path.write_text(text + f"\n--- stdout ---\n{stdout}\n--- stderr ---\n{stderr}")
    if rc != 0 or not text:
        raise RuntimeError(f"codex exit {rc}: {stderr[-500:]}")
    return text


def default_call(agent: str, prompt: str, raw_path: Path) -> str:
    return {"claude": call_claude, "codex": call_codex}[agent](prompt, raw_path)


# --------------------------------------------------------------------------- runner

def mark_memorised(ledger_path: Path, verdicts: dict[str, bool]) -> None:
    """Set ``memorised`` on ledger entries (dict keyed by id, or list of {"id": ...})."""
    ledger: Any = json.loads(ledger_path.read_text()) if ledger_path.exists() else {}
    if isinstance(ledger, list):
        by_id = {e.get("id"): e for e in ledger}
        for tid, v in verdicts.items():
            if tid not in by_id:
                by_id[tid] = {"id": tid}
                ledger.append(by_id[tid])
            by_id[tid]["memorised"] = v
    else:
        entries = ledger.get("tasks", ledger) if isinstance(ledger.get("tasks"), dict) else ledger
        for tid, v in verdicts.items():
            entries.setdefault(tid, {})["memorised"] = v
    ledger_path.write_text(json.dumps(ledger, indent=2) + "\n")


def run_probe(
    tasks: list[Any],
    *,
    reference: Callable[[Any], str] = reference_diff,
    call: Caller = default_call,
    raw_dir: Path = MEMO_RAW,
    tasks_dir: Path = config.TASKS,
    workers: int = WORKERS,
) -> dict[str, bool | None]:
    """Probe every task with both agents; write tasks/<id>/memo.json and update the ledger.

    Returns {task_id: True (memorised) | False (clean) | None (a call failed and
    no agent crossed the threshold: re-run before selecting)}.
    """
    raw_dir.mkdir(parents=True, exist_ok=True)
    refs = {_get(t, "id"): reference(t) for t in tasks}
    jobs = []
    for t in tasks:
        statement = (_task_dir(t, tasks_dir) / "statement.md").read_text()
        prompt = build_prompt(statement, _get(t, "touched_files", []))
        for agent in config.AGENTS:
            jobs.append((t, agent, prompt, raw_dir / f"{_get(t, 'id')}.{agent}.txt"))

    def one(job: tuple[Any, str, str, Path]) -> tuple[str, str, dict[str, Any]]:
        t, agent, prompt, raw = job
        tid = _get(t, "id")
        try:
            text = call(agent, prompt, raw)
        except Exception as e:  # noqa: BLE001 - recorded, decided below
            return tid, agent, {"similarity": None, "raw": str(raw), "error": str(e)}
        return tid, agent, {"similarity": similarity(extract_diff(text), refs[tid]), "raw": str(raw)}

    memos: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for tid, agent, rec in ex.map(one, jobs):
            memos.setdefault(tid, {})[agent] = rec

    verdicts: dict[str, bool | None] = {}
    for t in tasks:
        tid = _get(t, "id")
        memo = memos[tid]
        (_task_dir(t, tasks_dir) / "memo.json").write_text(json.dumps(memo, indent=2) + "\n")
        sims = [r["similarity"] for r in memo.values()]
        if any(s is not None and s >= MEMORISED_THRESHOLD for s in sims):
            verdicts[tid] = True
        elif any(s is None for s in sims):
            verdicts[tid] = None
        else:
            verdicts[tid] = False

    decided = {k: v for k, v in verdicts.items() if v is not None}
    if decided:
        mark_memorised(tasks_dir / "_ledger.json", decided)
    return verdicts
