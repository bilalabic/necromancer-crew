"""PreToolUse guard: blocked and allowed calls in Crew (KAS) and kiro-cli payload shapes."""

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
    for name in ("steering", "agents", "hooks"):
        (path / ".kiro" / name).mkdir(parents=True)
    (path / "build").mkdir()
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


def kiro(name: str, tool_input: dict[str, Any], role: str = "necro-builder") -> dict[str, Any]:
    payload: dict[str, Any] = {
        "hook_event_name": "preToolUse",
        "tool_name": name,
        "tool_input": tool_input,
        "cwd": "C:/elsewhere",
    }
    if role:
        payload["agent_role"] = role
    return payload


def shell_kas(command: str, role: str = "necro-builder") -> dict[str, Any]:
    return kas(command, {"command": command}, role)


def shell_kiro(command: str, role: str = "necro-builder") -> dict[str, Any]:
    return kiro("execute_bash", {"command": command}, role)


BLOCKED_COMMANDS = [
    "cat .env",
    "type .env.local",
    "Get-Content .\\.env",
    "cp .env.example .env",
    "echo X > .env",
    "echo X >> config/.env.production",
    "bash -lc 'cat .env'",
    "python -c \"print(open('.env').read())\"",
    "git add .env",
    "git push --force",
    "git push -f origin main",
    "git push --force-with-lease origin b",
    "git push origin +main",
    "git -C repo push -fu origin b",
    "rm -rf build",
    "rm -fr build",
    "rm -r build",
    "rm --recursive build",
    "Remove-Item -Recurse build",
    "Remove-Item build -Force -Recurse",
    "ri -r build",
    "rmdir /s /q build",
    "rd /s build",
    "del /s build",
    'cmd /c "rd /s /q build"',
    'powershell -Command "Remove-Item -Recurse build"',
    "git clean -fd",
    "git reset --hard",
    "find . -delete",
    'wsl -d Ubuntu -- bash -lc "rm -rf build"',
    "ls; rm -rf build",
    "echo X > .kiro/hooks/a.json",
    "Set-Content -Path .kiro/steering/x.md -Value y",
    "Copy-Item a.json .kiro/agents/a.json",
    "cp a.md .kiro\\steering\\a.md",
]

ALLOWED_COMMANDS = [
    "git log --oneline",
    "git status",
    'git commit -m "document .env handling"',
    'git commit -m ".env"',
    "cat .env.example",
    "rm file.txt",
    "rm -v file.txt",
    "Remove-Item file.txt",
    'echo ".env"',
    "git clean -n",
    "git reset --soft HEAD~1",
    "cat .kiro/steering/necro-rules.md",
    "ls -la",
    "uv run pytest -q",
]


@pytest.mark.parametrize("command", BLOCKED_COMMANDS)
@pytest.mark.parametrize("shape", [shell_kas, shell_kiro])
def test_blocked_commands(command: str, shape: Any, config: Path) -> None:
    """Covers hooks R1, R2, R3, R4."""
    code, stderr = run_guard(shape(command), config)
    assert code == 2, command
    assert stderr.startswith("necro-guard: blocked.")
    assert "\n" not in stderr.strip()


@pytest.mark.parametrize("command", ALLOWED_COMMANDS)
@pytest.mark.parametrize("shape", [shell_kas, shell_kiro])
def test_allowed_commands(command: str, shape: Any, config: Path) -> None:
    """Covers hooks R1, R2, R3, R4."""
    assert run_guard(shape(command), config) == (0, "")


def test_title_only_shell_payload_is_checked(config: Path) -> None:
    """Covers hooks R2, R3."""
    assert run_guard(kas("git push --force"), config)[0] == 2
    assert run_guard(kas("rm -rf build"), config)[0] == 2
    assert run_guard(kas("git log"), config)[0] == 0


def test_env_file_tools(config: Path, repo: Path) -> None:
    """Covers hooks R1."""
    for payload in (
        kas(f"Reading {repo}/.env"),
        kas("Editing x", {"file_path": str(repo / ".env.production")}),
        kiro("fs_read", {"operations": [{"mode": "Line", "path": ".env.local"}]}),
        kiro("fs_write", {"command": "create", "path": "a/.env", "file_text": "K=V"}),
        kiro("fs_read", {"operations": [{"mode": "Line", "path": "C:/x/.env"}]}, role=""),
    ):
        assert run_guard(payload, config)[0] == 2, payload
    for payload in (
        kas(f"Reading {repo}/.env.example"),
        kiro("fs_read", {"operations": [{"mode": "Line", "path": ".env.example"}]}),
        kiro("fs_write", {"command": "create", "path": "src/environment.py", "file_text": "x"}),
        kiro("fs_write", {"command": "create", "path": "src/.envrc", "file_text": "x"}),
    ):
        assert run_guard(payload, config)[0] == 0, payload


def test_protected_dirs_written_by_non_architect(config: Path, repo: Path) -> None:
    """Covers hooks R4."""
    steering = repo / ".kiro" / "steering" / "a.md"
    blocked = [
        kas(f"Editing {steering}", {"path": str(steering)}),
        kas(f"Editing {steering}"),
        kiro("fs_write", {"command": "create", "path": ".kiro/agents/x.json", "file_text": "{}"}),
        kiro(
            "fs_write",
            {"command": "create", "path": str(steering), "file_text": "x"},
            "necro-tester",
        ),
        kiro("fs_write", {"command": "create", "path": str(steering), "file_text": "x"}, role=""),
        kiro("fs_write", {"path": "a.md", "cwd": str(repo / ".kiro" / "hooks"), "file_text": "x"}),
    ]
    for payload in blocked:
        code, stderr = run_guard(payload, config)
        assert code == 2, payload
        assert "necro-architect" in stderr
    # relative path under a cwd inside the protected folder
    payload = kiro("fs_write", {"path": ".kiro/hooks/a.json", "cwd": str(repo), "file_text": "x"})
    assert run_guard(payload, config)[0] == 2


def test_protected_dirs_allowed_cases(config: Path, repo: Path, tmp_path: Path) -> None:
    """Covers hooks R4."""
    steering = repo / ".kiro" / "steering" / "a.md"
    allowed = [
        kas(f"Editing {steering}", {"path": str(steering)}, role="necro-architect"),
        shell_kiro(f"echo x > {steering}", role="necro-architect"),
        kas(f"Reading {steering}", {"path": str(steering)}),
        kiro("fs_read", {"operations": [{"path": ".kiro/steering/a.md"}]}),
        # an unrelated chat with a relative path and no cwd is not in the product repo
        kiro(
            "fs_write", {"command": "create", "path": ".kiro/agents/x.json", "file_text": "{}"}, ""
        ),
        # the Crew-managed home-level ~/.kiro is not protected
        kiro(
            "fs_write",
            {
                "command": "create",
                "path": str(tmp_path / "home/.kiro/agents/x.json"),
                "file_text": "{}",
            },
        ),
        kiro(
            "fs_write", {"command": "create", "path": str(repo / "src" / "a.py"), "file_text": "x"}
        ),
    ]
    for payload in allowed:
        assert run_guard(payload, config)[0] == 0, payload


def test_delete_tool(config: Path, repo: Path) -> None:
    """Covers hooks R3."""
    assert run_guard(kiro("delete", {"path": str(repo / "build")}), config)[0] == 2
    assert (
        run_guard(kas(f"Deleting {repo / 'build'}", {"path": str(repo / "build")}), config)[0] == 2
    )
    assert run_guard(kiro("delete", {"path": str(repo / "file.txt")}), config)[0] == 0


PM = "necro-pm"


@pytest.mark.parametrize("target", ["necro-builder", "necro-architect", "necro-designer"])
def test_pm_may_spawn_allowed_agents(config: Path, target: str) -> None:
    """Covers hooks R5."""
    for payload in (
        kas("Spawning agent", {"agent": target, "task": "x"}, PM),
        kas("spawn_run", {"tasks": [{"task": "x", "agent": target}], "agents": [target]}, PM),
        kiro("spawn_sub_agents", {"agents": [{"agent_or_mode": target, "prompt": "p"}]}, PM),
        kiro("invoke_sub_agent", {"agent_name": target, "prompt": "p"}, PM),
    ):
        assert run_guard(payload, config)[0] == 0, payload


def test_pm_cannot_spawn_other_agents(config: Path) -> None:
    """Covers hooks R5."""
    for payload in (
        kas("Spawning agent", {"agent": "kirocrew-worker", "task": "x"}, PM),
        kiro("spawn_run", {"tasks": [{"task": "x"}], "agents": ["necro-builder", "kirocrew"]}, PM),
        kiro(
            "spawn_sub_agents", {"agents": [{"agent_or_mode": "necro-hacker", "prompt": "p"}]}, PM
        ),
        kiro(
            "use_subagent",
            {
                "command": "InvokeSubagents",
                "content": {"subagents": [{"agent_name": "other", "query": "q"}]},
            },
            PM,
        ),
        kiro("invoke_sub_agent", {"agentName": "general-purpose"}, PM),
    ):
        code, stderr = run_guard(payload, config)
        assert code == 2, payload
        assert "necro-pm may only start" in stderr


def test_other_roles_are_not_restricted_by_spawn_check(config: Path) -> None:
    """Covers hooks R5."""
    for role in ("necro-builder", "kirocrew", ""):
        payload = kiro("spawn_run", {"agent": "kirocrew-worker", "task": "x"}, role)
        assert run_guard(payload, config)[0] == 0


def test_pm_allowed_list_comes_from_config(tmp_path: Path, repo: Path) -> None:
    """Covers hooks R5."""
    path = tmp_path / "custom.json"
    path.write_text(
        json.dumps({"product_repo": str(repo), "pm_subagents": ["necro-scout"]}), encoding="utf-8"
    )
    assert run_guard(kiro("spawn_run", {"agent": "necro-scout"}, PM), path)[0] == 0
    assert run_guard(kiro("spawn_run", {"agent": "necro-builder"}, PM), path)[0] == 2


def test_payload_without_tool_fields_is_allowed(config: Path) -> None:
    """Covers hooks R8."""
    assert run_guard({"hook_event_name": "PreToolUse"}, config)[0] == 0
    assert run_guard({"tool_name": 5, "tool_input": "oops"}, config)[0] == 0


def worktree_config(tmp_path: Path, repo: Path) -> tuple[Path, Path]:
    root = tmp_path / ".kirocrew-work"
    tree = root / "task-1"
    (tree / ".kiro" / "steering").mkdir(parents=True)
    path = tmp_path / "wt-config.json"
    path.write_text(
        json.dumps({"product_repo": str(repo), "worktree_root": str(root)}), encoding="utf-8"
    )
    return path, tree


def test_worktrees_are_protected_like_the_product_repo(tmp_path: Path, repo: Path) -> None:
    """Covers hooks R4."""
    config, tree = worktree_config(tmp_path, repo)
    target = tree / ".kiro" / "steering" / "a.md"
    for payload in (
        kas(f"Editing {target}", {"path": str(target)}),
        kiro("fs_write", {"command": "create", "path": str(target), "file_text": "x"}),
        kiro("fs_write", {"path": ".kiro/agents/a.json", "cwd": str(tree), "file_text": "x"}),
        shell_kiro(f"echo x > {target}"),
        shell_kiro(f"Set-Content -Path {tree / '.kiro' / 'hooks' / 'h.json'} -Value x"),
    ):
        code, stderr = run_guard(payload, config)
        assert code == 2, payload
        assert "necro-architect" in stderr


def test_worktree_allowed_cases(tmp_path: Path, repo: Path) -> None:
    """Covers hooks R4."""
    config, tree = worktree_config(tmp_path, repo)
    target = tree / ".kiro" / "steering" / "a.md"
    for payload in (
        kas(f"Editing {target}", {"path": str(target)}, role="necro-architect"),
        kas(f"Reading {target}", {"path": str(target)}),
        kiro("fs_write", {"command": "create", "path": str(tree / "src" / "a.py")}),
        kiro("fs_write", {"command": "create", "path": str(tmp_path / ".kirocrew-work" / "x.md")}),
        kiro(
            "fs_write",
            {"command": "create", "path": str(tmp_path / "other" / ".kiro" / "steering" / "a.md")},
        ),
    ):
        assert run_guard(payload, config)[0] == 0, payload


PLAIN_PUSHES = [
    "git push origin feature",
    "git push --set-upstream origin feature",
    "git -C C:\\work\\repo push origin feature",
    "cmd /c git push origin feature",
    "git push",
]


@pytest.mark.parametrize("command", PLAIN_PUSHES)
@pytest.mark.parametrize("role", ["necro-builder", "necro-pm", "necro-architect"])
def test_necro_agents_never_push(command: str, role: str, config: Path) -> None:
    """Covers hooks R2."""
    code, stderr = run_guard(shell_kas(command, role=role), config)
    assert code == 2, command
    assert "never pushes" in stderr


@pytest.mark.parametrize("command", PLAIN_PUSHES[:2])
@pytest.mark.parametrize("role", ["", "kirocrew"])
def test_plain_push_allowed_for_other_agents(command: str, role: str, config: Path) -> None:
    """Covers hooks R2."""
    assert run_guard(shell_kas(command, role=role), config) == (0, "")


@pytest.mark.parametrize(
    "command",
    [
        "gh pr merge 3 --squash",
        "gh -R bilalabic/x pr merge 3",
        "cmd /c gh pr merge 3",
        "gh api -X PUT repos/bilalabic/x/pulls/3/merge",
        "gh api graphql -f query='mutation { mergePullRequest(input: {}) { clientMutationId } }'",
    ],
)
def test_necro_agents_never_merge_prs(command: str, config: Path) -> None:
    """Covers hooks R2."""
    code, stderr = run_guard(shell_kas(command, role="necro-pm"), config)
    assert code == 2, command
    assert "human merges" in stderr


@pytest.mark.parametrize(
    "command",
    ["gh pr create --fill", "gh pr view 3", "gh pr list", "gh api repos/bilalabic/x/pulls/3"],
)
def test_other_gh_pr_commands_are_allowed(command: str, config: Path) -> None:
    """Covers hooks R2."""
    assert run_guard(shell_kas(command, role="necro-pm"), config) == (0, "")


@pytest.mark.parametrize("role", ["Necro-Builder", " necro-pm "])
def test_role_is_normalized(role: str, config: Path) -> None:
    """Covers hooks R2."""
    code, stderr = run_guard(shell_kas("git push origin feature", role=role), config)
    assert code == 2
    assert "never pushes" in stderr


@pytest.mark.parametrize(
    "command",
    [
        "git -C C:\\work\\repo -c core.pager=more log -1",
        "git -c core.fsmonitor=evil status",
        "git --config-env=core.pager=X log",
        "git --exec-path=C:\\x status",
    ],
)
def test_inline_git_config_denied_for_necro_agents(command: str, config: Path) -> None:
    """Covers hooks R10."""
    code, stderr = run_guard(shell_kas(command, role="necro-reviewer"), config)
    assert code == 2, command
    assert "inline git config" in stderr


def test_inline_git_config_left_to_other_agents_and_log_c(config: Path) -> None:
    """Covers hooks R10."""
    assert run_guard(shell_kas("git -c core.pager=more log -1", role=""), config) == (0, "")
    assert run_guard(shell_kas("git log -c -1", role="necro-reviewer"), config) == (0, "")


@pytest.mark.parametrize(
    "command",
    [
        "gh pr -R owner/repo merge 3",
        'gh alias set m "pr merge"',
        "gh repo sync owner/repo",
        "gh api -X POST repos/o/r/merges -f base=main -f head=x",
        "gh api --method PATCH repos/o/r/git/refs/heads/main",
        "gh api repos/o/r/contents/a.md -F message=x",
        "gh api graphql -f query=mutation",
    ],
)
def test_gh_writes_denied_for_necro_agents(command: str, config: Path) -> None:
    """Covers hooks R2."""
    code, _ = run_guard(shell_kas(command, role="necro-pm"), config)
    assert code == 2, command


@pytest.mark.parametrize(
    "command",
    [
        "$env:GIT_CONFIG_PARAMETERS=\"'core.pager=x'\"; git log",
        "env GIT_PAGER=evil git log",
        "GIT_EXEC_PATH=/tmp git status",
        "set GIT_DIR=C:\\other\\.git && git log",
        "$env:GIT_CONFIG_COUNT=1; git status",
    ],
)
def test_git_env_variables_denied_for_necro_agents(command: str, config: Path) -> None:
    """Covers hooks R10."""
    code, stderr = run_guard(shell_kas(command, role="necro-reviewer"), config)
    assert code == 2, command
    assert "GIT_*" in stderr


def test_git_env_variables_left_to_other_agents(config: Path) -> None:
    """Covers hooks R10."""
    assert run_guard(shell_kas("env GIT_PAGER=cat git log", role=""), config) == (0, "")
    assert run_guard(shell_kas('git log --grep "GIT_X=1"', role="necro-reviewer"), config) == (
        0,
        "",
    )


@pytest.mark.parametrize(
    "command",
    [
        "gh api repos/o/r/merges -fbase=main -fhead=x",
        "gh api repos/o/r/contents/a.md -Fmessage=x",
        "gh extension install owner/ext",
        "gh workflow run deploy.yml",
    ],
)
def test_more_gh_writes_denied_for_necro_agents(command: str, config: Path) -> None:
    """Covers hooks R2."""
    code, _ = run_guard(shell_kas(command, role="necro-pm"), config)
    assert code == 2, command


@pytest.mark.parametrize("command", ["$s='push'; git $s origin feature", "git %S% origin x"])
def test_variable_git_subcommand_denied_for_necro_agents(command: str, config: Path) -> None:
    """Covers hooks R2."""
    code, stderr = run_guard(shell_kas(command), config)
    assert code == 2, command
    assert "not a built-in git command" in stderr


@pytest.mark.parametrize(
    "command",
    [
        "${env:GIT_CONFIG_PARAMETERS}='x'; git log",
        "$env:GIT_PAGER+='x'; git log",
        "Set-Item Env:GIT_PAGER x; git log",
        "New-Item Env:\\GIT_DIR -Value C:\\x; git log",
        "[Environment]::SetEnvironmentVariable('GIT_DIR','C:\\x'); git log",
    ],
)
def test_powershell_git_env_spellings_denied(command: str, config: Path) -> None:
    """Covers hooks R10."""
    code, stderr = run_guard(shell_kas(command, role="necro-reviewer"), config)
    assert code == 2, command
    assert "GIT_*" in stderr


@pytest.mark.parametrize(
    "command", [". gh pr merge 5", ". git push origin feature:feature", ". git ('pu'+'sh') x"]
)
def test_dot_source_does_not_hide_git_or_gh(command: str, config: Path) -> None:
    """Covers hooks R2."""
    code, _ = run_guard(shell_kas(command, role="necro-pm"), config)
    assert code == 2, command


@pytest.mark.parametrize(
    "command",
    [
        "python -c \"import os; os.system('gh pr merge 5')\"",
        "echo gh pr merge 5 | cmd",
        "[scriptblock]::Create('gh pr merge 5').Invoke()",
        "node -e \"require('child_process').execSync('gh api -X PUT x')\"",
    ],
)
def test_hidden_gh_writes_denied_for_necro_agents(command: str, config: Path) -> None:
    """Covers hooks R2."""
    code, _ = run_guard(shell_kas(command, role="necro-pm"), config)
    assert code == 2, command


@pytest.mark.parametrize("command", ["gh pr view 5", "gh pr list", 'echo "use gh pr merge"'])
def test_plain_gh_reads_pass_for_necro_agents(command: str, config: Path) -> None:
    """Covers hooks R2."""
    assert run_guard(shell_kas(command, role="necro-pm"), config) == (0, "")


@pytest.mark.parametrize(
    "command",
    [
        '& "g$()h" pr merge 5',
        '& ("g"+"h") pr merge 5',
        "cmd /c g^h pr merge 5",
        '& "g`h" pr merge 5',
        "$a='g'+'h'; & $a pr merge 5",
    ],
)
def test_runtime_built_gh_merge_denied_for_necro(command: str, config: Path) -> None:
    """Covers hooks R2."""
    code, stderr = run_guard(shell_kas(command, role="necro-pm"), config)
    assert code == 2, command
    assert "merge" in stderr, command


@pytest.mark.parametrize(
    "command",
    [
        '& "g$()it" "pu$()sh" origin feature',
        "& ('gi'+'t') ('pu'+'sh') origin feature",
        "cmd /c g^it pu^sh origin feature",
        '& "g`it" "pu`sh" origin feature',
    ],
)
def test_runtime_built_git_push_denied_for_necro(command: str, config: Path) -> None:
    """Covers hooks R2."""
    code, stderr = run_guard(shell_kas(command, role="necro-builder"), config)
    assert code == 2, command
    assert (
        "never pushes" in stderr
        or "not a built-in git command" in stderr
        or "by its literal name" in stderr
    ), command


@pytest.mark.parametrize(
    "command",
    [
        "python -c \"print('x`ny')\"",
        'echo "$(Get-Date)"',
        "$msg = 'ab' + 'cd'",
    ],
)
def test_runtime_built_names_do_not_block_ordinary_necro_commands(
    command: str, config: Path
) -> None:
    """Covers hooks R2."""
    assert run_guard(shell_kas(command, role="necro-builder"), config) == (0, "")


@pytest.mark.parametrize(
    "command",
    [
        "& \"g$('i')t\" \"pu$('s')h\" origin HEAD:main",
        "& \"g$('h')\" pr merge 5",
        "& (-join('g','i','t')) (-join('p','u','s','h')) origin HEAD:main",
        "& ('{0}{1}' -f 'gi','t') ('{0}{1}' -f 'pu','sh') origin HEAD:main",
        "& ('gh') pr merge 5",
        "& ('git') push origin feature",
        "$a='gi'+'t'; $b='pu'+'sh'; & $a $b origin HEAD:main",
        "& ([char]103+[char]104) pr merge 5",
        "cmd /c \"& (-join('g','h')) pr merge 5\"",
    ],
)
def test_non_literal_command_names_denied_for_necro(command: str, config: Path) -> None:
    """Covers hooks R2."""
    code, stderr = run_guard(shell_kas(command, role="necro-pm"), config)
    assert code == 2, command
    assert stderr.startswith("necro-guard: blocked."), command


@pytest.mark.parametrize(
    "command",
    [
        "git log --format=%an%x09%s -1",
        "git show HEAD^ --stat",
        "python -c \"print('x`ny')\"",
        'echo "$(Get-Date)"',
        "uv run pytest -q",
        "git status",
        "(Get-Date)",
        "ls | ForEach-Object { $_.Name }",
        "$x = Get-Content README.md",
    ],
)
def test_literal_names_still_pass_for_necro(command: str, config: Path) -> None:
    """Covers hooks R2."""
    assert run_guard(shell_kas(command, role="necro-builder"), config) == (0, "")
