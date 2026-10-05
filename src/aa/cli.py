"""`aa <subcommand>` entry point. Later tasks register more subcommands here."""
from __future__ import annotations

import argparse
import json
import sys

from aa import config


def _cmd_substrate_fetch(args: argparse.Namespace) -> int:
    from aa.substrate import fetch_base
    print(fetch_base())
    return 0


def _cmd_variant_build(args: argparse.Namespace) -> int:
    from aa.substrate import build_variant
    print(build_variant(args.cond))
    return 0


def _cmd_suite_baseline(args: argparse.Namespace) -> int:
    from aa.suite import node_mismatch, run_suite
    # Condition A runs on the base checkout itself (the lint-script patch does not
    # touch tests and base already has node_modules); other conditions run on
    # their variant tree, which must have been built and installed first.
    tree = config.WORK / "actual-base" if args.cond == "A" else config.WORK / "variants" / args.cond
    if not (tree / "node_modules").exists():
        print(f"{tree} has no node_modules; run `yarn install --immutable` there first",
              file=sys.stderr)
        return 2
    if (mm := node_mismatch(tree)) is not None:
        print(f"node {mm[1]} on PATH, but {tree} pins {mm[0]} (.nvmrc)", file=sys.stderr)
        return 2
    res = run_suite(tree, timeout=args.timeout)
    out = config.WORK / f"baseline-{args.cond}.json"
    out.write_text(json.dumps(res.to_json(), indent=2) + "\n")
    print(f"{out}: passed={len(res.passed)} failed={len(res.failed)} skipped={len(res.skipped)}")
    for t in sorted(res.failed):
        print(f"  FAILED {t}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="aa")
    sub = p.add_subparsers(dest="group", required=True)

    sp = sub.add_parser("substrate", help="Actual checkout").add_subparsers(dest="cmd", required=True)
    sp.add_parser("fetch", help="clone Actual and check out BASE").set_defaults(func=_cmd_substrate_fetch)

    vp = sub.add_parser("variant", help="condition trees").add_subparsers(dest="cmd", required=True)
    vb = vp.add_parser("build", help="build work/variants/<cond>")
    vb.add_argument("cond", choices=config.CONDITIONS)
    vb.set_defaults(func=_cmd_variant_build)

    sup = sub.add_parser("suite", help="loot-core vitest suite").add_subparsers(dest="cmd", required=True)
    sb = sup.add_parser("baseline", help="run full suite, write work/baseline-<cond>.json")
    sb.add_argument("--cond", default="A", choices=config.CONDITIONS)
    sb.add_argument("--timeout", type=int, default=3600)
    sb.set_defaults(func=_cmd_suite_baseline)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
