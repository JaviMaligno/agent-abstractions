import pytest

from aa.cli import build_parser


def test_parser_routes_task1_subcommands():
    p = build_parser()
    assert p.parse_args(["substrate", "fetch"]).func.__name__ == "_cmd_substrate_fetch"
    a = p.parse_args(["variant", "build", "AP"])
    assert a.cond == "AP" and a.func.__name__ == "_cmd_variant_build"
    a = p.parse_args(["suite", "baseline"])
    assert a.cond == "A" and a.func.__name__ == "_cmd_suite_baseline"


def test_parser_rejects_unknown_condition():
    with pytest.raises(SystemExit):
        build_parser().parse_args(["variant", "build", "B"])


@pytest.mark.parametrize("argv,func", [
    (["checker", "baseline"], "_cmd_checker_baseline"),
    (["checker", "canary", "--conds", "A"], "_cmd_checker_canary"),
    (["image", "build-cli"], "_cmd_image_build_cli"),
    (["evaluate", "--all", "--workers", "3"], "_cmd_evaluate"),
    (["evaluate", "runs/x"], "_cmd_evaluate"),
    (["tasks", "preview"], "_cmd_tasks_preview"),
    (["tasks", "mine", "--since", "2024-01-01"], "_cmd_tasks_mine"),
    (["tasks", "materialise", "--sha", "abc"], "_cmd_tasks_materialise"),
    (["memo-probe", "estimate"], "_cmd_memo_estimate"),
    (["memo-probe", "run", "--workers", "2"], "_cmd_memo_run"),
    (["image", "build", "AP"], "_cmd_image_build"),
    (["run", "--agent", "codex", "--conds", "A,AP", "--tasks", "t01"], "_cmd_run"),
    (["run-one", "--agent", "claude", "--cond", "A", "--task", "t01"], "_cmd_run_one"),
    (["view", "runs/x"], "_cmd_view"),
    (["status", "--watch"], "_cmd_status"),
    (["tables"], "_cmd_tables"),
    (["equivalence", "A", "AP"], "_cmd_equivalence"),
])
def test_parser_routes_later_subcommands(argv, func):
    assert build_parser().parse_args(argv).func.__name__ == func


def test_status_and_tables_run_on_fixtures(tmp_path, monkeypatch, capsys):
    import shutil
    from pathlib import Path

    from aa import cli, config
    src = Path(__file__).parent / "fixtures" / "viewer" / "rundirs"
    runs = tmp_path / "runs"
    shutil.copytree(src, runs)
    monkeypatch.setattr(config, "RUNS", runs)
    assert cli.main(["status", "--total-per-cell", "4"]) == 0
    assert (runs / "status.html").exists()
    assert cli.main(["tables", "--runs", str(runs), "--out", str(tmp_path / "out")]) == 0
    assert (tmp_path / "out" / "tables.md").exists()
