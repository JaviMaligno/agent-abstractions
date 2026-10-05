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
