from aa.suite import parse_vitest_json

REPORT = {
    "testResults": [
        {
            "name": "/x/packages/loot-core/src/server/db/index.test.ts",
            "assertionResults": [
                {"fullName": "db insert works", "status": "passed"},
                {"fullName": "db update fails", "status": "failed"},
                {"fullName": "db skip", "status": "pending"},
            ],
        }
    ]
}


def test_parse_vitest_json_ids_relative_to_loot_core():
    r = parse_vitest_json(REPORT, root="/x/packages/loot-core")
    assert r.passed == {"src/server/db/index.test.ts::db insert works"}
    assert r.failed == {"src/server/db/index.test.ts::db update fails"}
    assert r.skipped == {"src/server/db/index.test.ts::db skip"}


def test_parse_vitest_json_file_load_failure_counts_once():
    report = {"testResults": [{"name": "/x/packages/loot-core/src/a.test.ts",
                               "status": "failed", "assertionResults": []}]}
    r = parse_vitest_json(report, root="/x/packages/loot-core")
    assert r.failed == {"src/a.test.ts::<load>"}


def test_node_mismatch_reports_expected_and_actual(tmp_path):
    from aa.suite import node_mismatch
    (tmp_path / ".nvmrc").write_text("v24.18.1\n")
    assert node_mismatch(tmp_path, actual="v24.18.1") is None
    assert node_mismatch(tmp_path, actual="v22.14.0") == ("v24.18.1", "v22.14.0")
    assert node_mismatch(tmp_path / "missing", actual="v22.14.0") is None
