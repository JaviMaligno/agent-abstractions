"""Study-2 chain tasks: load and validate ``tasks2/<zone>/``.

Minimal loader written by the chain runner (plan Task 3) before Task 2 existed; Task 2
extends this module (sanity, consumers.json, references) without changing the shapes
below, which the runner depends on.

Layout (plan Task 2)::

    tasks2/<zone>/chain.json        {"zone": "Z1", "steps": [{"id": "T1", "kind": "rule",
                                      "consumers": ["..."]}, ...]}
    tasks2/<zone>/T<k>/statement.md  behaviour-only statement given to the agent
    tasks2/<zone>/T<k>/hidden/...    hidden tests (never read by the runner)

Step ids are ``T1..Tn`` in order; the runner carries the agent's tree from step to
step in this order.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from aa import config

TASKS2 = config.ROOT / "tasks2"
_STEP_RE = re.compile(r"^T(\d+)$")


class ChainError(ValueError):
    """A malformed ``tasks2/<zone>/`` directory."""


@dataclass(frozen=True)
class Step:
    id: str
    kind: str | None
    consumers: tuple[str, ...]
    statement_path: Path

    def statement(self) -> str:
        return self.statement_path.read_text()


@dataclass(frozen=True)
class Chain:
    zone: str
    root: Path
    steps: tuple[Step, ...]

    @property
    def step_ids(self) -> tuple[str, ...]:
        return tuple(s.id for s in self.steps)


def load_chain(zone: str, root: Path | None = None) -> Chain:
    """Load and validate ``<root>/<zone>/chain.json`` and its step statements."""
    zdir = (root or TASKS2) / zone
    meta_file = zdir / "chain.json"
    if not meta_file.exists():
        raise ChainError(f"{meta_file} missing")
    try:
        meta = json.loads(meta_file.read_text())
    except json.JSONDecodeError as e:
        raise ChainError(f"{meta_file}: {e}") from e
    if meta.get("zone") != zone:
        raise ChainError(f"{meta_file}: zone {meta.get('zone')!r} != directory {zone!r}")
    raw = meta.get("steps")
    if not isinstance(raw, list) or not raw:
        raise ChainError(f"{meta_file}: no steps")
    steps: list[Step] = []
    for i, s in enumerate(raw, start=1):
        sid = s.get("id") if isinstance(s, dict) else s
        m = _STEP_RE.match(str(sid))
        if not m or int(m.group(1)) != i:
            raise ChainError(f"{meta_file}: step {i} has id {sid!r}, expected 'T{i}'")
        st = zdir / sid / "statement.md"
        if not st.exists() or not st.read_text().strip():
            raise ChainError(f"{st} missing or empty")
        info = s if isinstance(s, dict) else {}
        steps.append(Step(id=sid, kind=info.get("kind"),
                          consumers=tuple(info.get("consumers") or ()), statement_path=st))
    return Chain(zone=zone, root=zdir, steps=tuple(steps))


def list_zones(root: Path | None = None) -> list[str]:
    """Zones that have a chain.json, sorted."""
    r = root or TASKS2
    if not r.exists():
        return []
    return sorted(p.name for p in r.iterdir() if (p / "chain.json").exists())
