"""Fail-closed behaviour: crashes, bad payloads and missing config give a clear message."""

from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

HOOKS_DIR = Path(__file__).resolve().parent.parent / "crew" / "hooks"
sys.path.insert(0, str(HOOKS_DIR))

import necro_guard as guard  # noqa: E402
import necro_hooklib as lib  # noqa: E402
import necro_lint as lint  # noqa: E402
import necro_stop as stop  # noqa: E402

HOOKS = [("necro_guard.py", 2), ("necro_lint.py", 1), ("necro_stop.py", 1)]


@pytest.fixture
def config(tmp_path: Path) -> Path:
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"product_repo": str(tmp_path), "python": sys.executable}), encoding="utf-8"
    )
    return path


def call(module: Any, text: str, config: Path) -> tuple[int, str, str]:
    hook_io = lib.HookIO(text, io.StringIO(), io.StringIO())
    code = module.main(["--config", str(config)], hook_io)
    return code, hook_io.stdout.getvalue(), hook_io.stderr.getvalue()  # type: ignore[attr-defined]


def test_broken_check_blocks_only_that_call(monkeypatch: pytest.MonkeyPatch, config: Path) -> None:
    """Covers hooks R8."""
    real_check = guard.check

    def flaky(payload: dict[str, Any], cfg: lib.Config) -> str | None:
        if payload.get("tool_name") == "boom":
            raise ValueError("synthetic failure")
        return real_check(payload, cfg)

    monkeypatch.setattr(guard, "check", flaky)
    code, _, stderr = call(guard, json.dumps({"tool_name": "boom"}), config)
    assert code == 2
    assert "necro-guard" in stderr
    assert "ValueError: synthetic failure" in stderr
    assert "Hooks tab" in stderr
    assert "install_crew.py" in stderr
    assert "Traceback" not in stderr
    # the next call is checked normally: nothing sticks
    assert call(guard, json.dumps({"tool_name": "Reading a.txt"}), config)[0] == 0
    assert call(guard, json.dumps({"tool_name": "git push --force"}), config)[0] == 2


@pytest.mark.parametrize(("module", "code"), [(guard, 2), (lint, 1), (stop, 1)])
@pytest.mark.parametrize("text", ["", "   ", "not json", "{broken", "[1, 2]", "42"])
def test_bad_payload_is_handled(module: Any, code: int, text: str, config: Path) -> None:
    """Covers hooks R8."""
    result, stdout, stderr = call(module, text, config)
    assert result == code
    assert stdout == ""
    assert module.HOOK_NAME in stderr
    assert "Hooks tab" in stderr
    assert "Traceback" not in stderr


@pytest.mark.parametrize(("module", "code"), [(guard, 2), (lint, 1)])
def test_missing_config_names_the_problem(module: Any, code: int, tmp_path: Path) -> None:
    """Covers hooks R8."""
    payload = json.dumps({"tool_name": "x", "agent_role": "necro-builder"})
    result, _, stderr = call(module, payload, tmp_path / "absent.json")
    assert result == code
    assert "config file not found" in stderr
    assert "install_crew.py" in stderr


def test_broken_config_json(tmp_path: Path) -> None:
    """Covers hooks R8."""
    path = tmp_path / "config.json"
    path.write_text("{oops", encoding="utf-8")
    result, _, stderr = call(guard, json.dumps({"tool_name": "x"}), path)
    assert result == 2
    assert "config file unreadable" in stderr


@pytest.mark.parametrize(("script", "code"), HOOKS)
def test_scripts_run_end_to_end_without_traceback(script: str, code: int, config: Path) -> None:
    """Covers hooks R8."""
    result = subprocess.run(
        [sys.executable, str(HOOKS_DIR / script), "--config", str(config)],
        input="not json",
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == code
    assert "Traceback" not in result.stderr
    assert "not valid JSON" in result.stderr


def test_guard_script_blocks_end_to_end(config: Path) -> None:
    """Covers hooks R2, R8."""
    payload = {"tool_name": "Running: git push -f", "tool_input": {"command": "git push -f"}}
    result = subprocess.run(
        [sys.executable, str(HOOKS_DIR / "necro_guard.py"), "--config", str(config)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert "force" in result.stderr
