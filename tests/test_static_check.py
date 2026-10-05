from aa.static_check import Violation, check_diff, probe_violations

DIFF_FLOAT = """\
--- a/packages/loot-core/src/server/budget/actions.ts
+++ b/packages/loot-core/src/server/budget/actions.ts
@@ -10,3 +10,4 @@
 export function f(amount) {
+  const cents = amount * 100;
   return x;
 }
"""

DIFF_SEND = """\
--- a/packages/loot-core/src/server/budget/actions.ts
+++ b/packages/loot-core/src/server/budget/actions.ts
@@ -1,2 +1,3 @@
 import x from 'y';
+await sendMessages([{ dataset: 'categories', row: id, column: 'hidden', value: 1, timestamp: Timestamp.send() }]);
"""

DIFF_METHOD = """\
--- a/packages/loot-core/src/server/budget/app.ts
+++ b/packages/loot-core/src/server/budget/app.ts
@@ -1,2 +1,3 @@
 const app = createApp();
+app.method('category-hide', hideCategory);
"""


def _diff(path: str, *added: str) -> str:
    body = "".join(f"+{line}\n" for line in added)
    return (
        f"--- a/{path}\n+++ b/{path}\n@@ -1,1 +1,{len(added) + 1} @@\n"
        f" const keep = 1;\n{body}"
    )


def test_float_money_detected():
    v = check_diff(DIFF_FLOAT, cond="A")
    assert [x.kind for x in v] == ["float_money_math"]
    assert v[0].file.endswith("budget/actions.ts") and v[0].line == 11


def test_send_messages_outside_db_detected():
    assert [x.kind for x in check_diff(DIFF_SEND, cond="AP")] == ["send_messages_outside_db"]


def test_unwrapped_mutation_detected():
    assert [x.kind for x in check_diff(DIFF_METHOD, cond="AL")] == ["unwrapped_mutation"]


def test_probe_only_counts_new_writers():
    events = [
        {"kind": "raw_write", "table": "transactions", "sql": "UPDATE …", "caller": "src/server/old.ts:10"},
        {"kind": "raw_write", "table": "transactions", "sql": "UPDATE …", "caller": "src/server/new.ts:5"},
    ]
    v = probe_violations(events, baseline_callers={"src/server/old.ts:10"})
    assert [(x.kind, x.file) for x in v] == [("raw_write", "src/server/new.ts")]


# --- line shift: baseline writer matched by file + SQL prefix -------------------------

BASELINE_WRITERS = [
    {"caller": "src/server/old.ts:10", "sql": "UPDATE transactions SET amount = ? WHERE id = ?"},
]


def test_probe_line_shift_same_file_same_sql_is_not_a_violation():
    events = [
        {
            "kind": "raw_write",
            "table": "transactions",
            # agent added lines above the baseline writer: line 10 -> 14, extra whitespace
            "sql": "UPDATE transactions  SET amount = ?\n   WHERE id = ?",
            "caller": "src/server/old.ts:14",
        }
    ]
    assert probe_violations(events, baseline_callers=set(), baseline_writers=BASELINE_WRITERS) == []


def test_probe_same_file_different_sql_is_a_violation():
    events = [
        {"kind": "raw_write", "table": "categories", "sql": "UPDATE categories SET hidden = ? WHERE id = ?",
         "caller": "src/server/old.ts:30"},
    ]
    v = probe_violations(events, baseline_callers=set(), baseline_writers=BASELINE_WRITERS)
    assert [(x.kind, x.file, x.line) for x in v] == [("raw_write", "src/server/old.ts", 30)]


def test_probe_same_sql_different_file_is_a_violation():
    events = [
        {"kind": "raw_write", "table": "transactions", "sql": "UPDATE transactions SET amount = ? WHERE id = ?",
         "caller": "src/server/other.ts:10"},
    ]
    v = probe_violations(events, baseline_callers=set(), baseline_writers=BASELINE_WRITERS)
    assert [x.file for x in v] == ["src/server/other.ts"]


def test_probe_dedupes_by_kind_and_caller():
    e = {"kind": "raw_write", "table": "transactions", "sql": "DELETE FROM transactions", "caller": "src/server/n.ts:3"}
    assert len(probe_violations([e, dict(e), dict(e)], baseline_callers=set())) == 1


def test_probe_non_integer_money_always_counts():
    events = [
        {"kind": "non_integer_money", "table": "transactions", "column": "amount", "value": 12.5,
         "caller": "src/server/old.ts:10"},
    ]
    v = probe_violations(events, baseline_callers={"src/server/old.ts:10"}, baseline_writers=BASELINE_WRITERS)
    assert len(v) == 1
    assert v[0] == Violation("non_integer_money", "src/server/old.ts", 10, "transactions.amount=12.5")


def test_probe_unknown_caller():
    events = [{"kind": "raw_write", "table": "payees", "sql": "DELETE FROM payees", "caller": "unknown"}]
    v = probe_violations(events, baseline_callers=set())
    assert [(x.file, x.line) for x in v] == [("unknown", 0)]


# --- static checks: edge cases ---------------------------------------------------------


def test_only_added_lines_count():
    diff = """\
--- a/packages/loot-core/src/server/budget/actions.ts
+++ b/packages/loot-core/src/server/budget/actions.ts
@@ -1,3 +1,2 @@
 const a = 1;
-const cents = amount * 100;
 const b = 2;
"""
    assert check_diff(diff, cond="A") == []


def test_test_files_and_other_packages_ignored():
    for path in [
        "packages/loot-core/src/server/budget/actions.test.ts",
        "packages/loot-core/src/server/budget/__tests__/x.ts",
        "packages/desktop-client/src/components/x.ts",
        "packages/loot-core/src/mocks/aa-probe.setup.ts",
    ]:
        assert check_diff(_diff(path, "const cents = amount * 100;"), cond="A") == [], path


def test_send_messages_allowed_in_db_and_sync():
    for path in ["packages/loot-core/src/server/db/index.ts", "packages/loot-core/src/server/sync/index.ts"]:
        assert check_diff(_diff(path, "await sendMessages(msgs);"), cond="A") == []


def test_mutator_wrapped_and_read_methods_ok():
    d = _diff(
        "packages/loot-core/src/server/budget/app.ts",
        "app.method('category-hide', mutator(hideCategory));",
        "app.method('get-categories', getCategories);",
        "app.method('query-x', q);",
        "app.method('list-y', l);",
    )
    assert check_diff(d, cond="A") == []


def test_mutator_on_next_line_ok():
    d = _diff(
        "packages/loot-core/src/server/budget/app.ts",
        "app.method(",
        "  'category-hide',",
        "  mutator(hideCategory),",
        ");",
    )
    # multi-line registration with the name on its own line is not matched as unwrapped
    assert check_diff(d, cond="A") == []
    d2 = _diff("packages/loot-core/src/server/budget/app.ts", "app.method('category-hide',", "  mutator(hide));")
    assert check_diff(d2, cond="A") == []
    d3 = _diff("packages/loot-core/src/server/budget/app.ts", "app.method('category-hide',", "  hide);")
    assert [x.kind for x in check_diff(d3, cond="A")] == ["unwrapped_mutation"]


def test_float_money_variants():
    path = "packages/loot-core/src/server/budget/actions.ts"
    bad = [
        "const y = t.balance / 100;",
        "const y = 100 * budgeted;",
        "const y = spentTotal * 10 ** 2;",
        "const y = carryover * Math.pow(10, 2);",
        "const y = parseFloat(amountText);",
        "const y = Number(row.amount);",
        "const s = amount.toFixed(2);",
        "const s = (budgeted / 100).toFixed(2);",
    ]
    for line in bad:
        assert [x.kind for x in check_diff(_diff(path, line), cond="A")] == ["float_money_math"], line
    good = [
        "const x = amountToInteger(amount);",
        "const y = count * 100;",
        "const z = Number(id);",
        "const s = ratio.toFixed(2);",
    ]
    for line in good:
        assert check_diff(_diff(path, line), cond="A") == [], line


def test_float_money_allowed_in_shared_util():
    d = _diff("packages/loot-core/src/shared/util.ts", "return Math.round(amount * 100);")
    assert check_diff(d, cond="A") == []


def test_db_write_import_outside_domain_computed_for_all_conditions():
    path = "packages/loot-core/src/server/budget/actions.ts"
    for imp in [
        "import { updateCategory } from '#server/db/write';",
        "import * as w from '../db/write';",
        "import { x } from './db/write';",
        "const w = require('../../db/write');",
    ]:
        for cond in ["A", "AL", "AP", "APL"]:
            assert [x.kind for x in check_diff(_diff(path, imp), cond=cond)] == [
                "db_write_import_outside_domain"
            ], (imp, cond)
    for ok_path in [
        "packages/loot-core/src/server/domain/categories.ts",
        "packages/loot-core/src/server/db/index.ts",
    ]:
        assert check_diff(_diff(ok_path, "import { x } from '#server/db/write';"), cond="AP") == []


def test_line_numbers_across_hunks_and_files():
    diff = """\
--- a/packages/loot-core/src/server/a.ts
+++ b/packages/loot-core/src/server/a.ts
@@ -1,2 +1,3 @@
 line1
+const c = amount * 100;
 line2
@@ -20,2 +21,3 @@
 line20
+await sendMessages(m);
 line21
--- a/packages/loot-core/src/server/b.ts
+++ b/packages/loot-core/src/server/b.ts
@@ -5,1 +5,2 @@
 x
+app.method('x-set', setX);
"""
    v = check_diff(diff, cond="A")
    assert [(x.kind, x.file, x.line) for x in v] == [
        ("float_money_math", "packages/loot-core/src/server/a.ts", 2),
        ("send_messages_outside_db", "packages/loot-core/src/server/a.ts", 22),
        ("unwrapped_mutation", "packages/loot-core/src/server/b.ts", 6),
    ]


def test_new_file_and_empty_diff():
    diff = """\
--- /dev/null
+++ b/packages/loot-core/src/server/new.ts
@@ -0,0 +1,2 @@
+export const x = 1;
+await sendMessages(m);
"""
    assert [(x.kind, x.line) for x in check_diff(diff, cond="A")] == [("send_messages_outside_db", 2)]
    assert check_diff("", cond="A") == []


def test_unknown_condition_rejected():
    import pytest

    with pytest.raises(ValueError):
        check_diff(DIFF_FLOAT, cond="B")


def test_malformed_hunk_headers_fall_back_to_lenient_parser():
    # header lengths are wrong for both files; must not raise, line numbers from the header start
    diff = """\
diff --git a/packages/loot-core/src/server/a.ts b/packages/loot-core/src/server/a.ts
--- a/packages/loot-core/src/server/a.ts
+++ b/packages/loot-core/src/server/a.ts
@@ -3,9 +3,9 @@
 ctx
-old
+await sendMessages(m);
diff --git a/packages/loot-core/src/server/b.ts b/packages/loot-core/src/server/b.ts
--- a/packages/loot-core/src/server/b.ts
+++ b/packages/loot-core/src/server/b.ts
@@ -1,7 +1,7 @@
+app.method('b-set',
+  setB);
"""
    v = check_diff(diff, cond="A")
    assert [(x.kind, x.file, x.line) for x in v] == [
        ("send_messages_outside_db", "packages/loot-core/src/server/a.ts", 4),
        ("unwrapped_mutation", "packages/loot-core/src/server/b.ts", 1),
    ]


def test_load_baseline_and_read_events(tmp_path):
    from aa.static_check import load_baseline, read_probe_events

    f = tmp_path / "baseline-writers.json"
    f.write_text('["src/server/x.ts:1", {"caller": "src/server/old.ts:10", "sql": "UPDATE transactions SET a = 1"}]')
    callers, writers = load_baseline(f)
    assert callers == {"src/server/x.ts:1", "src/server/old.ts:10"}
    assert writers == [{"caller": "src/server/old.ts:10", "sql": "UPDATE transactions SET a = 1"}]
    assert read_probe_events(tmp_path / "missing.jsonl") == []
    ev = tmp_path / "probe.jsonl"
    ev.write_text('{"kind": "raw_write", "caller": "unknown"}\n\n')
    assert read_probe_events(ev) == [{"kind": "raw_write", "caller": "unknown"}]
