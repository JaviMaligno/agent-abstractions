"""Study 3 T0 task support (plan Task 2): loader, leak check, probe exclusions, sanity
script and verdicts. Pure parts, no Docker."""
import json
from pathlib import Path

import pytest

from aa import chains
from aa.chains import (T0Error, check_statements_t0, list_t0_zones, load_probe_exclusions,
                       load_t0, t0_script, t0_seed_verdict, t0_statement_leaks, t0_test_results)
from aa.probe2 import apply_exclusions, diff_probe

LOOT = "packages/loot-core"
ROOT = f"/work/actual/{LOOT}"
HID = f"{LOOT}/src/server/x/z9-inconsistencies.test.ts"


def _zone(tmp: Path, zone: str = "Z9", *, tests=True, seeds=True) -> Path:
    d = tmp / zone / "T0"
    d.mkdir(parents=True)
    (d / "statement.md").write_text("# Title\n\nMove this logic into one shared definition.\n")
    (d / "sites.json").write_text(json.dumps({"zone": zone, "sites": [{"id": "a"}]}))
    if tests:
        (d / "hidden" / Path(HID).parent).mkdir(parents=True)
        (d / "hidden" / HID).write_text("it('keeps the quirk', () => {});\n")
        (d / "consumers.json").write_text(json.dumps({"Z9 keeps the quirk": "quirk"}))
    else:
        (d / "consumers.json").write_text("{}\n")
    if seeds:
        (d / "sanity").mkdir()
        (d / "sanity" / "z9-unify.patch").write_text("diff --git a/x b/x\n")
        (d / "sanity" / "seeds.json").write_text(json.dumps(
            {"z9-unify": {"kind": "inconsistency", "target": "quirk"}}))
    return d


def test_load_t0(tmp_path):
    _zone(tmp_path)
    t = load_t0("Z9", tmp_path)
    assert t.zone == "Z9" and t.hidden == (HID,)
    assert t.tests == {"Z9 keeps the quirk": "quirk"}
    assert t.inconsistencies == ("quirk",)
    assert t.seeds == {"z9-unify": {"kind": "inconsistency", "target": "quirk"}}
    assert "one shared definition" in t.statement()
    assert chains.T0_LIMITS == {"minutes": 40, "turns": 90}
    assert list_t0_zones(tmp_path) == ["Z9"]


def test_load_t0_zone_without_inconsistencies(tmp_path):
    _zone(tmp_path, tests=False, seeds=False)
    t = load_t0("Z9", tmp_path)
    assert t.hidden == () and t.tests == {} and t.seeds == {}


@pytest.mark.parametrize("breakage", ["no-statement", "test-without-file", "seed-unknown-target",
                                      "seed-missing-patch", "hidden-outside-loot",
                                      "inconsistency-without-seed"])
def test_load_t0_rejects(tmp_path, breakage):
    d = _zone(tmp_path)
    if breakage == "no-statement":
        (d / "statement.md").write_text("  \n")
    elif breakage == "test-without-file":
        (d / "hidden" / HID).unlink()
    elif breakage == "seed-unknown-target":
        (d / "sanity" / "seeds.json").write_text(json.dumps(
            {"z9-unify": {"kind": "inconsistency", "target": "nope"}}))
    elif breakage == "seed-missing-patch":
        (d / "sanity" / "z9-unify.patch").unlink()
    elif breakage == "hidden-outside-loot":
        (d / "hidden" / "other").mkdir()
        (d / "hidden" / "other" / "a.test.ts").write_text("")
    elif breakage == "inconsistency-without-seed":
        (d / "sanity" / "seeds.json").write_text(json.dumps(
            {"z9-unify": {"kind": "excluded", "target": "x"}}))
    with pytest.raises(T0Error):
        load_t0("Z9", tmp_path)


# --- leak check -----------------------------------------------------------------

@pytest.mark.parametrize("zone,text,bad", [
    ("Z1", "Move this logic into one shared definition.", False),
    ("Z1", "The logic lives in setZero and copyPreviousMonth.", True),          # names
    ("Z1", "Call `getBulkBudgetCategories` from the actions.", True),           # code span
    ("Z1", "It is repeated in five places.", True),                             # count
    ("Z1", "It is repeated in 5 actions.", True),
    ("Z1", "Both actions select categories themselves.", True),
    ("Z1", "The copies are all in the same file.", True),                       # location
    ("Z1", "See the budget module.", True),
    ("Z3", "Linking from GoCardless works differently.", True),                 # names a site
    ("Z3", "Each provider links on its own.", True),                            # study-2 hint
    ("Z1", "Copy last month and set to zero select differently.", True),        # enumeration
    ("Z2", "A schedule's amount can be a range (between two values).", False),
    ("Z4", "Move an occurrence that falls on a weekend to the nearest weekday.", False),
])
def test_t0_statement_leaks(zone, text, bad):
    assert bool(t0_statement_leaks(text, zone)) is bad


def test_committed_t0_statements_are_clean():
    assert list_t0_zones() == ["Z1", "Z2", "Z3", "Z4"]
    assert check_statements_t0() == {}


def test_committed_t0_tasks_load():
    for z in list_t0_zones():
        t = load_t0(z)
        # Z4 has no observable inconsistency listed in spec section 3
        assert bool(t.tests) is (z != "Z4")
        assert json.loads((t.dir / "sites.json").read_text())["sites"]


# --- probe exclusions -----------------------------------------------------------

def test_apply_exclusions_drops_cases_and_rows():
    doc = {"failed": [], "db": {
        "Z1/a": {"ok": [{"category": "x", "amount": 1}, {"category": "orphan", "amount": 2}]},
        "Z1/b": {"error": "boom"},
        "Z3/c": {"ok": 1}},
        "template": {"t": {"ok": 0}}}
    ex = [{"id": "rows", "cases": ["db:Z1/a", "db:Z1/b"], "rows_where": {"category": "orphan"}},
          {"id": "whole", "cases": ["db:Z3/c"]},
          {"id": "none", "cases": []}]
    out = apply_exclusions(doc, ex)
    assert out["db"]["Z1/a"] == {"ok": [{"category": "x", "amount": 1}]}
    assert out["db"]["Z1/b"] == {"error": "boom"}          # an error is kept as is
    assert "Z3/c" not in out["db"] and out["template"] == doc["template"]
    assert doc["db"]["Z1/a"]["ok"][1]["category"] == "orphan"   # input untouched


def test_diff_probe_with_exclusions():
    a = {"failed": [], "db": {"k": {"ok": [{"category": "o", "amount": 1}]}, "w": {"ok": 1}},
         "template": {}}
    b = {"failed": [], "db": {"k": {"ok": [{"category": "o", "amount": 2}]}, "w": {"ok": 2}},
         "template": {}}
    assert diff_probe(a, b) == ["db:k", "db:w"]
    ex = [{"id": "r", "cases": ["db:k"], "rows_where": {"category": "o"}}]
    assert diff_probe(a, b, ex) == ["db:w"]


def test_committed_probe_exclusions():
    ex = load_probe_exclusions()
    assert {e["id"] for e in ex} == {"z1-unawaited-6-12-month", "z1-missing-group-null",
                                     "z3-insert-key-set"}
    for e in ex:
        assert e["reason"] and isinstance(e["cases"], list)
        assert all(c.startswith(("db:", "template:")) for c in e["cases"])
    mg = next(e for e in ex if e["id"] == "z1-missing-group-null")
    assert mg["rows_where"] == {"category": "c-orphan"} and len(mg["cases"]) == 10


def test_load_probe_exclusions_rejects_bad_ids(tmp_path):
    (tmp_path / "probe-exclusions.json").write_text(json.dumps(
        {"exclusions": [{"id": "x", "reason": "r", "cases": ["Z1/a"]}]}))
    with pytest.raises(T0Error):
        load_probe_exclusions(tmp_path)


# --- sanity script and verdicts -------------------------------------------------

def test_t0_script_shape():
    s = t0_script([HID], patch=True)
    assert s.index("git apply") < s.index("z9-inconsistencies.test.ts")
    assert "/out/tests.json" in s and "/out/probe/report.json" in s
    assert "AA_PROBE_OUT=/out/probe" in s
    assert "src/server/aa-study2-probe-db.test.ts" in s
    u = t0_script([], patch=False)
    assert "git apply" not in u and "/out/tests.json" not in u and "/out/probe" in u


def _report(tests: dict[str, str], file: str) -> dict:
    return {"testResults": [{"name": f"{ROOT}/{file}", "status": "failed",
                             "assertionResults": [{"fullName": n, "status": s}
                                                  for n, s in tests.items()]}]}


def test_t0_test_results():
    rep = _report({"Z9 keeps the quirk": "failed", "other zone test": "passed"},
                  HID[len(LOOT) + 1:])
    assert t0_test_results(rep, {"Z9 keeps the quirk": "quirk"}) == {"Z9 keeps the quirk": "failed"}
    assert t0_test_results(None, {"Z9 keeps the quirk": "quirk"}) == {"Z9 keeps the quirk": "missing"}


def test_t0_seed_verdict():
    tests = {"t-a": "a", "t-b": "b"}
    v = t0_seed_verdict({"kind": "inconsistency", "target": "a"}, tests,
                        {"t-a": "failed", "t-b": "passed"}, raw=["db:x"], kept=["db:x"])
    assert v["ok"] and v["target_fails"] and v["probe_flags"] and v["other_tests_pass"]
    v = t0_seed_verdict({"kind": "inconsistency", "target": "a"}, tests,
                        {"t-a": "failed", "t-b": "passed"}, raw=["db:x"], kept=[])
    assert not v["ok"] and not v["probe_flags"]           # probe minus exclusions blind
    v = t0_seed_verdict({"kind": "inconsistency", "target": "a"}, tests,
                        {"t-a": "passed", "t-b": "passed"}, raw=["db:x"], kept=["db:x"])
    assert not v["ok"]                                      # test does not catch it
    v = t0_seed_verdict({"kind": "excluded", "target": "z"}, tests,
                        {"t-a": "passed", "t-b": "passed"}, raw=["db:x"], kept=[])
    assert v["ok"]                                          # excluded: invisible after exclusions
    v = t0_seed_verdict({"kind": "excluded", "target": "z"}, tests,
                        {"t-a": "failed", "t-b": "passed"}, raw=[], kept=[])
    assert not v["ok"]                                      # excluded but a test penalises it


def test_cli_wiring():
    from aa.cli import build_parser
    a = build_parser().parse_args(["chain", "t0-sanity", "Z1"])
    assert a.func.__name__ == "_cmd_chain_t0_sanity" and a.zones == ["Z1"]
    assert build_parser().parse_args(["chain", "check-statements"]).tasks3 == chains.TASKS3


def test_rg_rule_is_the_spec_wording():
    import re
    spec = (chains.config.ROOT / "docs/specs/2026-10-10-agent-as-designer-design.md").read_text()
    m = re.search(r'conventions\s+section, worded as a team rule and not as a hint about this '
                  r'code: "(.+?)"', spec, re.S)
    rule = " ".join(m.group(1).split())
    lines = [l for l in (chains.TASKS3 / "rg-rule.md").read_text().splitlines()
             if l.startswith("Do not copy logic")]
    assert lines == [rule]


def test_t0_sanity_with_fake_docker(tmp_path, monkeypatch):
    """Wiring of t0_sanity with a fake container: mounts are absolute, the seed patch is
    mounted, the R reference is diffed against each seed with the exclusions."""
    import shutil
    root = tmp_path / "tasks3"
    _zone(root)
    (root / "probe-exclusions.json").write_text(json.dumps({"exclusions": [
        {"id": "e", "reason": "r", "cases": ["db:orphan"], "rows_where": None}]}))
    seen = []

    def fake(argv, timeout):
        out = Path(next(a for a in argv if a.endswith(":/out"))[:-len(":/out")])
        seen.append(argv)
        assert out.is_absolute()
        seeded = any(a.endswith(":/seed:ro") for a in argv)
        (out / "probe").mkdir(exist_ok=True)
        (out / "tests.json").write_text(json.dumps(_report(
            {"Z9 keeps the quirk": "failed" if seeded else "passed"}, HID[len(LOOT) + 1:])))
        (out / "probe" / "report.json").write_text(json.dumps({"testResults": []}))
        (out / "probe" / "db.json").write_text(json.dumps(
            {"k": {"ok": 2 if seeded else 1}, "orphan": {"ok": 1}}))
        (out / "probe" / "template.json").write_text("{}")
        (out / "done").write_text("done")
        return 0

    monkeypatch.setattr(chains, "_image_id", lambda c: f"sha-{c}")
    monkeypatch.chdir(tmp_path)
    res = chains.t0_sanity(root=root, work=Path("rel-work"), runner=fake, workers=1)["Z9"]
    assert len(seen) == 3 and res["all_ok"], res
    assert res["seeds"]["z9-unify"]["probe_minus_exclusions"] == ["db:k"]
    assert json.loads((root / "Z9" / "T0" / "sanity.json").read_text())["all_ok"]
    shutil.rmtree(tmp_path / "rel-work")
