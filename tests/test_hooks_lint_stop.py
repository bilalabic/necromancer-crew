"""PostToolUse lint and Stop test hooks, against a fake product repo."""

from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "crew" / "hooks"))

import necro_hooklib as lib
import necro_lint as lint
import necro_stop as stop

FAKE_LINT = """\
import pathlib, sys
root = pathlib.Path(__file__).resolve().parent.parent
with (root / "lint_runs.txt").open("a") as log:
    log.write(" ".join(sys.argv[1:]) + "\\n")
bad = [a for a in sys.argv[1:] if "BAD" in pathlib.Path(a).read_text()]
if bad:
    print("lint: FAILED for " + ", ".join(bad), file=sys.stderr)
    sys.exit(1)
"""

FAKE_TESTS = """\
import pathlib, sys
root = pathlib.Path(__file__).resolve().parent.parent
with (root / "test_runs.txt").open("a") as log:
    log.write("run\\n")
if (root / "fail.flag").exists():
    print("tests: FAILED test_x", file=sys.stderr)
    sys.exit(1)
print("tests ok")
"""


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "product"
    (path / "scripts").mkdir(parents=True)
    (path / "scripts" / "lint_python.py").write_text(FAKE_LINT, encoding="utf-8")
    (path / "scripts" / "run_task_tests.py").write_text(FAKE_TESTS, encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    (path / ".git" / "info" / "exclude").write_text("scripts/\n*.txt\n*.flag\n", encoding="utf-8")
    return path


@pytest.fixture
def config(tmp_path: Path, repo: Path) -> Path:
    path = tmp_path / "hookcfg" / "config.json"
    path.parent.mkdir()
    path.write_text(
        json.dumps({"product_repo": str(repo), "python": sys.executable}), encoding="utf-8"
    )
    return path


def call(module: Any, payload: dict[str, Any], config: Path) -> tuple[int, str, str]:
    hook_io = lib.HookIO(json.dumps(payload), io.StringIO(), io.StringIO())
    code = module.main(["--config", str(config)], hook_io)
    return code, hook_io.stdout.getvalue(), hook_io.stderr.getvalue()  # type: ignore[attr-defined]


def runs(repo: Path, name: str) -> int:
    path = repo / name
    return len(path.read_text().splitlines()) if path.exists() else 0


def test_lint_passes_and_records_nothing(config: Path, repo: Path) -> None:
    """Covers hooks R6."""
    source = repo / "src" / "a.py"
    source.parent.mkdir()
    source.write_text("x = 1\n", encoding="utf-8")
    payload = {"tool_name": f"Editing {source}", "agent_role": "necro-builder"}  # KAS shape
    assert call(lint, payload, config)[0] == 0
    assert runs(repo, "lint_runs.txt") == 1
    assert lib.read_state(config.parent / "state.json").get("lint_failures") == {}


def test_lint_failure_is_recorded_then_cleared(config: Path, repo: Path) -> None:
    """Covers hooks R6."""
    source = repo / "src" / "a.py"
    source.parent.mkdir()
    source.write_text("BAD\n", encoding="utf-8")
    payload = {  # kiro-cli shape
        "tool_name": "fs_write",
        "tool_input": {"command": "create", "path": str(source), "file_text": "BAD"},
    }
    code, _, stderr = call(lint, payload, config)
    assert code == 1
    assert "lint failed for a.py" in stderr
    state = lib.read_state(config.parent / "state.json")
    assert len(state["lint_failures"]) == 1
    source.write_text("x = 1\n", encoding="utf-8")
    assert call(lint, payload, config)[0] == 0
    assert lib.read_state(config.parent / "state.json")["lint_failures"] == {}


def test_lint_ignores_other_files(config: Path, repo: Path, tmp_path: Path) -> None:
    """Covers hooks R6."""
    outside = tmp_path / "other.py"
    outside.write_text("x\n", encoding="utf-8")
    notes = repo / "notes.md"
    notes.write_text("x\n", encoding="utf-8")
    for payload in (
        {"tool_name": f"Editing {outside}"},
        {"tool_name": f"Editing {notes}"},
        {"tool_name": "Running: ls", "tool_response": {"output": "a.py"}},
        {"tool_name": "fs_write", "tool_input": {"path": str(repo / "missing.py")}},
    ):
        assert call(lint, payload, config)[0] == 0
    assert runs(repo, "lint_runs.txt") == 0


def stop_payload(role: str = "necro-builder", count: int = 0) -> dict[str, Any]:
    return {"hook_event_name": "Stop", "agent_role": role, "hook_continuation_count": count}


def test_stop_skips_other_agents_and_clean_repos(config: Path, repo: Path) -> None:
    """Covers hooks R7."""
    (repo / "a.py").write_text("x\n", encoding="utf-8")
    assert call(stop, stop_payload("kirocrew"), config) == (0, "", "")
    assert call(stop, {"hook_event_name": "Stop"}, config) == (0, "", "")
    (repo / "a.py").unlink()
    assert call(stop, stop_payload(), config) == (0, "", "")
    assert runs(repo, "test_runs.txt") == 0


def test_stop_runs_tests_once_per_fingerprint(config: Path, repo: Path) -> None:
    """Covers hooks R7."""
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    assert call(stop, stop_payload(), config) == (0, "", "")
    assert call(stop, stop_payload(), config) == (0, "", "")
    assert runs(repo, "test_runs.txt") == 1
    (repo / "a.py").write_text("x = 2\n", encoding="utf-8")
    call(stop, stop_payload(), config)
    assert runs(repo, "test_runs.txt") == 2


def test_stop_blocks_necro_agent_on_failure_then_warns(config: Path, repo: Path) -> None:
    """Covers hooks R7."""
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "fail.flag").write_text("", encoding="utf-8")
    code, stdout, _ = call(stop, stop_payload(count=0), config)
    decision = json.loads(stdout)
    assert code == 0
    assert decision["decision"] == "block"
    assert "tests: FAILED test_x" in decision["reason"]
    code, stdout, _ = call(stop, stop_payload(count=1), config)
    assert json.loads(stdout)["decision"] == "block"
    code, stdout, stderr = call(stop, stop_payload(count=2), config)
    assert (code, stdout) == (1, "")
    assert "tests: FAILED test_x" in stderr
    assert runs(repo, "test_runs.txt") == 1  # same fingerprint: the failure is replayed
    (repo / "fail.flag").unlink()
    (repo / "a.py").write_text("x = 3\n", encoding="utf-8")
    assert call(stop, stop_payload(), config) == (0, "", "")
    assert runs(repo, "test_runs.txt") == 2


def test_stop_reports_recorded_lint_failure(config: Path, repo: Path) -> None:
    """Covers hooks R7."""
    source = repo / "a.py"
    source.write_text("BAD\n", encoding="utf-8")
    call(lint, {"tool_name": f"Editing {source}"}, config)
    code, stdout, _ = call(stop, stop_payload(), config)
    assert code == 0
    assert "lint failed" in json.loads(stdout)["reason"] or "lint_python.py" in stdout


def test_stop_timeout_only_warns(monkeypatch: pytest.MonkeyPatch, config: Path, repo: Path) -> None:
    """Covers hooks R7."""
    (repo / "a.py").write_text("x\n", encoding="utf-8")

    def slow(*_: Any, **__: Any) -> Any:
        raise subprocess.TimeoutExpired("x", 1)

    monkeypatch.setattr(lib, "run_product_script", slow)
    code, stdout, stderr = call(stop, stop_payload(), config)
    assert (code, stdout) == (1, "")
    assert "timed out" in stderr


def worktree_setup(tmp_path: Path, repo: Path, with_script: bool) -> tuple[Path, Path]:
    tree = tmp_path / ".kirocrew-work" / "task-7"
    (tree / "src").mkdir(parents=True)
    if with_script:
        (tree / "scripts").mkdir()
        (tree / "scripts" / "lint_python.py").write_text(
            FAKE_LINT.replace("lint_runs.txt", "wt_lint_runs.txt"), encoding="utf-8"
        )
    path = tmp_path / "wt-config.json"
    path.write_text(
        json.dumps(
            {
                "product_repo": str(repo),
                "python": sys.executable,
                "worktree_root": str(tmp_path / ".kirocrew-work"),
            }
        ),
        encoding="utf-8",
    )
    return path, tree


def test_lint_uses_the_worktrees_own_script(tmp_path: Path, repo: Path) -> None:
    """Covers hooks R6."""
    config, tree = worktree_setup(tmp_path, repo, with_script=True)
    source = tree / "src" / "a.py"
    source.write_text("BAD\n", encoding="utf-8")
    code, _, stderr = call(lint, {"tool_name": f"Editing {source}"}, config)
    assert code == 1
    assert "lint failed for a.py" in stderr
    assert runs(tree, "wt_lint_runs.txt") == 1
    assert runs(repo, "lint_runs.txt") == 0
    source.write_text("x = 1\n", encoding="utf-8")
    assert call(lint, {"tool_name": f"Editing {source}"}, config)[0] == 0


def test_lint_falls_back_to_product_script_with_worktree_cwd(tmp_path: Path, repo: Path) -> None:
    """Covers hooks R6."""
    config, tree = worktree_setup(tmp_path, repo, with_script=False)
    source = tree / "src" / "a.py"
    source.write_text("x = 1\n", encoding="utf-8")
    assert call(lint, {"tool_name": f"Editing {source}"}, config)[0] == 0
    # the product script ran (cwd = worktree, so its log path is relative to the product repo)
    assert runs(repo, "lint_runs.txt") == 1


def test_lint_ignores_dirs_outside_the_worktree_root(tmp_path: Path, repo: Path) -> None:
    """Covers hooks R6."""
    config, _ = worktree_setup(tmp_path, repo, with_script=True)
    stray = tmp_path / "elsewhere" / "a.py"
    stray.parent.mkdir()
    stray.write_text("x\n", encoding="utf-8")
    assert call(lint, {"tool_name": f"Editing {stray}"}, config)[0] == 0
    assert runs(repo, "lint_runs.txt") == 0


def test_stop_ignores_worktree_changes(tmp_path: Path, repo: Path) -> None:
    """Covers hooks R7."""
    config, tree = worktree_setup(tmp_path, repo, with_script=True)
    (tree / "src" / "a.py").write_text("x\n", encoding="utf-8")
    assert call(stop, stop_payload(), config) == (0, "", "")
    assert runs(repo, "test_runs.txt") == 0
