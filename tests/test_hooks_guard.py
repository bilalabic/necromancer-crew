"""necro-guard blocks exactly two things: any `.env` access, and a force push."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "crew" / "hooks"))

import necro_guard as guard
import necro_hooklib as lib


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "product"
    (path / "build").mkdir(parents=True)
    (path / "file.txt").write_text("x", encoding="utf-8")
    return path


@pytest.fixture
def config(tmp_path: Path, repo: Path) -> Path:
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps({"product_repo": str(repo), "python": sys.executable}), encoding="utf-8"
    )
    return path


def run_guard(payload: dict[str, Any], config: Path) -> tuple[int, str]:
    hook_io = lib.HookIO(json.dumps(payload), io.StringIO(), io.StringIO())
    code = guard.main(["--config", str(config)], hook_io)
    return code, hook_io.stderr.getvalue()  # type: ignore[attr-defined]


def kas(
    title: str, tool_input: dict[str, Any] | None = None, role: str = "necro-builder"
) -> dict[str, Any]:
    payload: dict[str, Any] = {"hook_event_name": "PreToolUse", "tool_name": title}
    if tool_input is not None:
        payload["tool_input"] = tool_input
    if role:
        payload["agent_role"] = role
    return payload


def shell(command: str, role: str = "necro-builder") -> dict[str, Any]:
    return kas(command, {"command": command}, role)


def denied(payload: dict[str, Any], config: Path) -> bool:
    return run_guard(payload, config)[0] == 2


# --- block a: .env access ---

ENV_COMMANDS = [
    "cat .env",
    "type .env",
    "Get-Content .env",
    "cat .env.local",
    "cat path/to/.env",
    "cp .env .env.bak",
    "echo X > .env",
    "Set-Content -Path .env -Value x",
    "rm .env",
    "grep KEY .env",
    "rg TOKEN .env",
    "Select-String -Path .env -Pattern KEY",
    "python -c \"print(open('.env').read())\"",
    "node -e \"require('fs').readFileSync('.env')\"",
    'cmd /c "type .env"',
    'powershell -Command "Get-Content .env"',
    "ls; cat .env",
]


@pytest.mark.parametrize("command", ENV_COMMANDS)
@pytest.mark.parametrize("role", ["necro-builder", "necro-architect", "kirocrew", ""])
def test_env_access_is_denied_for_every_agent(command: str, role: str, config: Path) -> None:
    """Covers hooks R1."""
    code, stderr = run_guard(shell(command, role=role), config)
    assert code == 2, command
    assert ".env" in stderr


@pytest.mark.parametrize(
    "tool_input",
    [
        {"path": ".env"},
        {"path": "C:/p/.env.local"},
        {"file_path": ".env"},
        {"path": ".env", "content": "KEY=1"},
    ],
)
def test_env_access_by_file_tool_is_denied(tool_input: dict[str, Any], config: Path) -> None:
    """Covers hooks R1."""
    assert denied(kas("fs_write", tool_input), config)


def test_env_access_from_a_call_title_is_denied(config: Path) -> None:
    """Covers hooks R1."""
    assert denied({"tool_name": "Reading C:/p/.env", "agent_role": "necro-builder"}, config)


@pytest.mark.parametrize(
    "command",
    [
        "cat .env.example",
        "cp .env.example docs/env-vars.md",
        "grep .env README.md",
        "rg '.env' docs",
        "echo .env",
        "git commit -m 'document .env'",
        "cat environment.txt",
        "cat .environment",
    ],
)
def test_env_example_and_mentions_are_allowed(command: str, config: Path) -> None:
    """Covers hooks R1."""
    assert run_guard(shell(command), config) == (0, "")


TEMPLATES = [
    ".env.example",
    ".ENV.EXAMPLE",
    "apps/web/.env.local.example",
    ".env.production.sample",
    ".env.template",
    "C:/p/notebook-necromancer/.env.example",
]


@pytest.mark.parametrize("path", TEMPLATES)
@pytest.mark.parametrize("role", ["necro-builder", "kirocrew", ""])
def test_env_templates_are_writable_by_every_agent(path: str, role: str, config: Path) -> None:
    """Covers hooks R1. A template lists variable names and holds no secret."""
    for tool in ("fs_write", "str_replace"):
        payload = kas(tool, {"path": path, "content": "OPENAI_API_KEY_PUBLIC=\n"}, role)
        assert run_guard(payload, config) == (0, ""), (tool, path)
    for command in (
        f"echo NECRO_X= >> {path}",
        f"Add-Content -Path {path} -Value 'NECRO_X='",
        f"cp .env.example {path}",
        f"python -c \"print(open('{path}').read())\"",
    ):
        assert run_guard(shell(command, role=role), config) == (0, ""), command


@pytest.mark.parametrize(
    "title",
    [
        "Editing C:\\p\\notebook-necromancer\\.env.example",
        "Editing C:\\p\\notebook-necromancer\\.env.example (2 edits)",
        "Creating apps/web/.env.local.example",
    ],
)
def test_env_template_titles_are_allowed(title: str, config: Path) -> None:
    """Covers hooks R1. A note after the path, such as "(2 edits)", is not part of the name."""
    assert run_guard({"tool_name": title, "agent_role": "necro-builder"}, config) == (0, "")


REAL_ENV_FILES = [
    ".env",
    ".env.local",
    ".env.production",
    ".env.development.local",
    ".env.production.local",
    ".env.example.local",
    ".env.test",
    ".env*",
    ".env.example*",
]


@pytest.mark.parametrize("path", REAL_ENV_FILES)
def test_real_env_files_stay_blocked(path: str, config: Path) -> None:
    """Covers hooks R1. Only the last suffix makes a template; a local copy is a real file."""
    assert denied(kas("fs_write", {"path": path, "content": "A=1"}), config), path
    assert denied(shell(f"cat {path}"), config), path
    assert denied(shell(f"cp .env.example {path}"), config), path


@pytest.mark.parametrize(
    "title",
    ["Editing C:\\p\\.env (2 edits)", "Reading C:\\p\\.env.local (lines 1-20)"],
)
def test_real_env_titles_with_a_note_stay_blocked(title: str, config: Path) -> None:
    """Covers hooks R1."""
    assert denied({"tool_name": title, "agent_role": "necro-builder"}, config), title


# --- block b: force push ---

FORCE_PUSHES = [
    "git push --force origin main",
    "git push -f origin main",
    "git push --force-with-lease origin feature",
    "git push --force-if-includes origin feature",
    "git push origin +main",
    "git push -uf origin feature",
    "git push --force",
    "git -C C:\\work\\repo push --force origin main",
    'cmd /c "git push --force origin main"',
    'powershell -Command "git push -f origin main"',
    "git fetch; git push --force origin main",
]


@pytest.mark.parametrize("command", FORCE_PUSHES)
@pytest.mark.parametrize("role", ["necro-builder", "necro-architect", "kirocrew", ""])
def test_force_push_is_denied_for_every_agent(command: str, role: str, config: Path) -> None:
    """Covers hooks R2."""
    code, stderr = run_guard(shell(command, role=role), config)
    assert code == 2, command
    assert "force pushing" in stderr


@pytest.mark.parametrize(
    "command",
    [
        "git push origin main",
        "git push origin feature",
        "git push -u origin feature",
        "git push origin feature:feature",
        "git push",
        "git -C C:\\work\\repo push origin main",
        "git push origin HEAD:main",
        "git commit -m 'force the issue'",
        "git log --grep force",
        "git fetch --force origin",
        "git pull --force",
    ],
)
@pytest.mark.parametrize("role", ["necro-builder", "kirocrew", ""])
def test_ordinary_pushes_are_allowed_for_every_agent(command: str, role: str, config: Path) -> None:
    """Covers hooks R2."""
    assert run_guard(shell(command, role=role), config) == (0, "")


# --- nothing else is blocked ---


@pytest.mark.parametrize(
    "command",
    [
        "rm -rf build",
        "Remove-Item -Recurse build",
        "rmdir /s /q build",
        "find . -delete",
        "git clean -fd",
        "git reset --hard",
        "gh pr merge 3 --squash",
        "gh api -X PUT repos/o/r/pulls/3/merge",
        "git -c core.pager=more log -1",
        "echo X > .kiro/hooks/a.json",
        "Set-Content -Path .kiro/steering/x.md -Value y",
        "iex 'git status'",
        "& $g push origin main",
        "& ('gi'+'t') push origin feature",
        "$env:GITHUB_TOKEN",
        "uv run pytest -q",
        "(Get-Date)",
        "ls | ForEach-Object { $_.Name }",
    ],
)
@pytest.mark.parametrize("role", ["necro-builder", "necro-pm", "kirocrew", ""])
def test_everything_else_is_allowed(command: str, role: str, config: Path) -> None:
    """Covers hooks R3."""
    assert run_guard(shell(command, role=role), config) == (0, "")


def test_a_spawn_is_not_restricted(config: Path) -> None:
    """Covers hooks R3."""
    payload = kas("spawn_run", {"agent": "some-other-agent", "task": "x"}, role="necro-pm")
    assert run_guard(payload, config) == (0, "")


def test_a_tool_calls_own_description_is_not_read_as_a_command(config: Path) -> None:
    """Covers hooks R1.

    `description` holds the letters of `script`, so a substring key match once read the call's
    own prose as a command and denied it for the words inside.
    """
    payload = shell("git push origin main")
    payload["tool_input"]["description"] = "force push the branch and read .env"
    assert run_guard(payload, config) == (0, "")


@pytest.mark.parametrize(
    ("key", "is_command"),
    [
        ("command", True),
        ("commands", True),
        ("shell_command", True),
        ("cmd", True),
        ("script", True),
        ("description", False),
    ],
)
def test_command_key_matching_respects_word_boundaries(key: str, is_command: bool) -> None:
    """Covers hooks R1."""
    found = lib.input_commands({key: "cat .env"})
    assert found == (["cat .env"] if is_command else [])
