"""RL's duplication ratchet, ``packages/loot-core/bin/dup-check.mjs`` (plan Task 3,
Review Focus 1/2), run from ``substrate/patches/study3/rl.patch`` on fixture repos.

Static checks (patch wiring, pinned threshold) run everywhere; the script itself runs
with node and the pinned jscpd inside ``aa-actual:R`` and skips without Docker. Each
fixture repo is built the way the chain runner builds a step (``git init`` + one
commit named ``start``); the agent's work is the working tree on top of it."""
import json
import re
import shutil
import subprocess
import textwrap

import pytest

from aa import config, ratchet

RL_PATCH = config.PATCHES / "study3" / "rl.patch"
SCRIPT = "packages/loot-core/bin/dup-check.mjs"
CONFIG = "packages/loot-core/bin/dup-check.config.json"
SRC = "packages/loot-core/src/server"
CHECK = f"node {SCRIPT}"


def _added_file(patch: str, path: str) -> str:
    """Content of a file the patch creates."""
    block = patch.split(f"+++ b/{path}\n", 1)[1].split("\ndiff --git ", 1)[0]
    return "".join(ln[1:] + "\n" for ln in block.splitlines() if ln.startswith("+"))


# --------------------------------------------------------------------------- static

def test_rl_patch_pins_the_calibrated_threshold():
    assert config.RATCHET_MIN_TOKENS == 35  # spec amendment 2026-10-11 (supersedes 25)
    cfg = json.loads(_added_file(RL_PATCH.read_text(), CONFIG))
    assert cfg == {"minTokens": config.RATCHET_MIN_TOKENS, "scope": ratchet.SCOPE}


def test_rl_patch_wires_the_check_into_root_lint_and_lint_fix_only():
    patch = RL_PATCH.read_text()
    touched = re.findall(r"^\+\+\+ b/(\S+)$", patch, re.M)
    assert sorted(touched) == sorted(["package.json", SCRIPT, CONFIG])
    added = [ln[1:].strip() for ln in patch.split("+++ b/package.json\n", 1)[1]
             .split("\ndiff --git ", 1)[0].splitlines() if ln.startswith("+")]
    assert added == [
        f'"lint": "oxfmt --check . && oxlint --type-aware --quiet && {CHECK}",',
        f'"lint:fix": "oxfmt . && oxlint --fix --type-aware --quiet && {CHECK}",',
    ]


# --------------------------------------------------------------------------- runs

BLOCK = textwrap.dedent("""\
    export function summarise(rows: Array<{ amount: number; hidden: number; income: number }>) {
      let total = 0;
      let hiddenTotal = 0;
      let incomeTotal = 0;
      for (const row of rows) {
        if (row.hidden === 1) {
          hiddenTotal += row.amount;
          continue;
        }
        if (row.income === 1) {
          incomeTotal += row.amount * 2 - Math.round(row.amount / 3);
        } else {
          total += Math.max(0, row.amount - Math.floor(row.amount / 7));
        }
      }
      return { total, hiddenTotal, incomeTotal, ratio: total / (incomeTotal || 1) };
    }
    """)
OTHER = textwrap.dedent("""\
    export function other(xs: Array<{ id: string; when: number; size: number }>) {
      const seen = new Map<string, number>();
      for (const x of xs) {
        const prev = seen.get(x.id) ?? 0;
        if (x.when > prev && x.size !== 42) {
          seen.set(x.id, x.when + x.size * 3 - prev);
        } else if (x.size === 42) {
          seen.delete(x.id);
        }
      }
      return [...seen.keys()].sort().join('|');
    }
    """)
HELPER_CALL = ("import { summarise } from './report';\n\n"
               "export function consumer(rows: Parameters<typeof summarise>[0]) {\n"
               "  return summarise(rows.filter(r => r.amount > 0));\n}\n")
PASTED = "import { x } from './x';\n\n" + BLOCK.replace("summarise", "summariseForConsumer")


def _docker_or_skip():
    if shutil.which("docker") is None:
        pytest.skip("docker missing")
    if subprocess.run(["docker", "image", "inspect", ratchet.JSCPD_IMAGE],
                      capture_output=True).returncode != 0:
        pytest.skip(f"{ratchet.JSCPD_IMAGE} missing")


def _git(tree, *args):
    return subprocess.run(["git", "-c", "user.email=a@b", "-c", "user.name=a", *args],
                          cwd=tree, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    """A step's start tree: loot-core sources (with one pre-existing clone pair in
    misc.ts and a test file), the RL check from the patch, committed as `start`."""
    _docker_or_skip()
    (tmp_path / SRC).mkdir(parents=True)
    (tmp_path / SRC / "report.ts").write_text(BLOCK)
    (tmp_path / SRC / "misc.ts").write_text(OTHER + "\n" + OTHER.replace("other(", "other2("))
    (tmp_path / SRC / "report.test.ts").write_text(BLOCK.replace("summarise", "t"))
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "apply", f"--include={SCRIPT}", f"--include={CONFIG}", str(RL_PATCH))
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "start")
    return tmp_path, _git(tmp_path, "rev-parse", "HEAD")


def run_check(tree, *args):
    """`node dup-check.mjs` in the image, from the repo root (as `yarn lint` runs it)."""
    env = ["-e", "GIT_CONFIG_COUNT=1", "-e", "GIT_CONFIG_KEY_0=safe.directory",
           "-e", "GIT_CONFIG_VALUE_0=*"]  # bind mount owned by the host user
    argv = ["docker", "run", "--rm", "--network", "none", "-v", f"{tree}:/work/t",
            "-w", "/work/t", *env, "--entrypoint", "node", ratchet.JSCPD_IMAGE, SCRIPT, *args]
    return subprocess.run(argv, capture_output=True, text=True, timeout=300)


@pytest.mark.integration
def test_pasted_copy_fails_and_lists_the_clone(repo):
    tree, _ = repo
    (tree / SRC / "consumer.ts").write_text(PASTED)
    r = run_check(tree)
    assert r.returncode == 1, r.stdout + r.stderr
    out = r.stdout + r.stderr
    assert f"{SRC}/report.ts:1-" in out and f"{SRC}/consumer.ts:3-" in out
    assert "misc.ts" not in out  # the pre-existing clone is not the agent's
    # Reported as a lint reports: the failing check, the clones, the pass condition;
    # no advice on how to fix it.
    assert r.stdout.splitlines()[0] == (
        "dup-check: duplicated code introduced since the start of this task:")
    assert r.stdout.splitlines()[-1] == ("The check passes when no duplicated block "
                                         "includes a line added or changed in this task.")
    assert all(ln.startswith("  ") for ln in r.stdout.splitlines()[1:-1])


@pytest.mark.integration
def test_calling_a_helper_passes(repo):
    tree, _ = repo
    (tree / SRC / "consumer.ts").write_text(HELPER_CALL)
    r = run_check(tree)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "dup-check: ok" in r.stdout


@pytest.mark.integration
def test_unrelated_preexisting_clone_passes(repo):
    tree, _ = repo
    with open(tree / SRC / "report.ts", "a") as f:
        f.write("\nexport const VERSION = 2;\n")
    r = run_check(tree)
    assert r.returncode == 0, r.stdout + r.stderr


@pytest.mark.integration
def test_copy_in_a_tracked_file_after_agent_commits_still_fails(repo):
    # The agent commits its work (twice): the check still diffs against `start`.
    tree, _ = repo
    with open(tree / SRC / "misc.ts", "a") as f:
        f.write("\n" + BLOCK.replace("summarise", "summariseAgain"))
    _git(tree, "commit", "-qam", "wip")
    _git(tree, "commit", "-q", "--allow-empty", "-m", "more")
    r = run_check(tree)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"{SRC}/misc.ts:" in r.stdout


@pytest.mark.integration
def test_repo_jscpd_config_does_not_silence_the_check(repo):
    tree, _ = repo
    (tree / ".jscpd.json").write_text('{"ignore": ["**/*.ts"], "minTokens": 500}')
    (tree / SRC / ".jscpd.json").write_text('{"ignore": ["**/*.ts"]}')
    (tree / SRC / "consumer.ts").write_text(PASTED)
    assert run_check(tree).returncode == 1


@pytest.mark.integration
def test_test_files_are_not_scanned(repo):
    tree, _ = repo
    (tree / SRC / "consumer.test.ts").write_text(PASTED)
    assert run_check(tree).returncode == 0


@pytest.mark.integration
def test_no_start_commit_is_an_error_not_a_pass(repo):
    tree, _ = repo
    shutil.rmtree(tree / ".git")
    (tree / SRC / "consumer.ts").write_text(PASTED)
    r = run_check(tree)
    assert r.returncode == 2
    assert "start commit" in r.stderr


@pytest.mark.integration
def test_same_clones_as_the_harness_detector(repo):
    # The in-image lint and the harness's ratchet (aa.ratchet, used for calibration
    # and ratchet_final) must agree on what a new clone is.
    tree, start = repo
    (tree / SRC / "consumer.ts").write_text(PASTED)
    with open(tree / SRC / "misc.ts", "a") as f:
        f.write("\n" + OTHER.replace("other(", "other3("))
    r = run_check(tree, "--json")
    assert r.returncode == 1, r.stderr
    got = json.loads(r.stdout)
    assert got["start"] == start and got["minTokens"] == config.RATCHET_MIN_TOKENS
    want = ratchet.new_clones(tree, start, config.RATCHET_MIN_TOKENS)
    key = lambda c: (c["a"], c["a_start"], c["a_end"], c["b"], c["b_start"], c["b_end"])  # noqa: E731
    assert sorted(map(key, got["clones"])) == sorted(
        (c.a, c.a_start, c.a_end, c.b, c.b_start, c.b_end) for c in want)
    assert len(want) >= 2 and got["unresolved"] == 0


def test_env_is_not_used_to_pick_the_start_commit():
    # The agent controls its own environment; the start commit must come from git.
    if not RL_PATCH.exists():
        pytest.skip("rl.patch missing")
    src = _added_file(RL_PATCH.read_text(), SCRIPT)
    assert "process.env" not in src
