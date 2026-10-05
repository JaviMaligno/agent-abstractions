from __future__ import annotations

import json
import os
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from aa.config import LOOT


@dataclass
class SuiteResult:
    passed: set[str] = field(default_factory=set)
    failed: set[str] = field(default_factory=set)
    skipped: set[str] = field(default_factory=set)
    raw: dict = field(default_factory=dict)

    def to_json(self) -> dict:
        return {"passed": sorted(self.passed), "failed": sorted(self.failed),
                "skipped": sorted(self.skipped)}

    @classmethod
    def from_json(cls, d: dict) -> "SuiteResult":
        return cls(passed=set(d.get("passed", [])), failed=set(d.get("failed", [])),
                   skipped=set(d.get("skipped", [])))


def parse_vitest_json(report: dict, root: str) -> SuiteResult:
    r = SuiteResult(raw=report)
    for f in report.get("testResults", []):
        rel = os.path.relpath(f["name"], root)
        for a in f.get("assertionResults", []):
            tid = f"{rel}::{a['fullName']}"
            {"passed": r.passed, "failed": r.failed}.get(a["status"], r.skipped).add(tid)
        if not f.get("assertionResults") and f.get("status") == "failed":
            # File failed to load (syntax/type error at import): count as one failure.
            r.failed.add(f"{rel}::<load>")
    return r


def node_mismatch(tree: Path, actual: str | None = None) -> tuple[str, str] | None:
    """(expected, actual) if the Node on PATH differs from the tree's .nvmrc, else None.

    Node 22 fails two loot-core charset tests that pass on Actual's pinned Node 24,
    so the suite must only ever run on the pinned version.
    """
    nvmrc = tree / ".nvmrc"
    if not nvmrc.exists():
        return None
    expected = nvmrc.read_text().strip()
    if actual is None:
        actual = subprocess.run(["node", "--version"], capture_output=True,
                                text=True).stdout.strip()
    return None if actual == expected else (expected, actual)


def run_suite(tree: Path, files: list[str] | None = None, timeout: int = 1200) -> SuiteResult:
    """Plain vitest run (no probe). For a probed run use aa.checker.run_with_probe:
    vitest 5 has no --setupFiles flag, so the probe goes in via a wrapper config."""
    loot = tree / LOOT
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "report.json"
        cmd = ["yarn", "vitest", "--run", "--reporter=json", f"--outputFile={out}"]
        cmd += files or []
        subprocess.run(cmd, cwd=loot, env={**os.environ, "ENV": "node"},
                       capture_output=True, text=True, timeout=timeout)
        if not out.exists():
            return SuiteResult(failed={"<suite>::<no report>"})
        return parse_vitest_json(json.loads(out.read_text()), root=str(loot))
