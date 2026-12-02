"""Guard bypasses found in review: hiding, grouping, relative paths, ancestors, spawn calls."""

from __future__ import annotations

import io
import json
import os
import subprocess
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


def shell(command: str, role: str = "necro-builder", cwd: str = "") -> dict[str, Any]:
    tool_input: dict[str, Any] = {"command": command}
    if cwd:
        tool_input["cwd"] = cwd
    return {"tool_name": "execute_bash", "tool_input": tool_input, "agent_role": role}


def tool(name: str, tool_input: dict[str, Any], role: str = "necro-builder") -> dict[str, Any]:
    return {"tool_name": name, "tool_input": tool_input, "agent_role": role}


def denied(payload: dict[str, Any], config: Path) -> bool:
    code, stderr = run_guard(payload, config)
    assert code in (0, 2)
    assert code == 0 or stderr.startswith("necro-guard: blocked.")
    return code == 2


# --- review item 1: iex, encoded commands, git aliases ---
HIDING = [
    "iex 'git push --force'",
    'Invoke-Expression "rm -rf build"',
    "echo x | iex",
    "powershell -EncodedCommand aGVsbG8=",
    "pwsh -e aGVsbG8=",
    "pwsh -ec aGVsbG8=",
    "pwsh -NoProfile -enc aGVsbG8=",
    'powershell -Command "iex $x"',
    'git -c alias.x="push --force" x',
    "git -calias.p=push p",
]


@pytest.mark.parametrize("command", HIDING)
def test_hidden_commands_are_denied(command: str, config: Path) -> None:
    """Covers hooks R2, R3."""
    assert denied(shell(command), config), command


def test_powershell_options_that_look_like_e_are_allowed(config: Path) -> None:
    """Covers hooks R3."""
    assert not denied(shell("pwsh -NoProfile -ExecutionPolicy Bypass -Command Get-Date"), config)
    assert not denied(shell("git -c user.name=x log"), config)


# --- review item 2: grouping and pipelines ---
GROUPED = [
    "& { Remove-Item -Recurse build }",
    "(Remove-Item -Recurse build)",
    "$null = Remove-Item -r build",
    "$x=Remove-Item -r build",
    "ls | ForEach-Object { rm -r $_ }",
    "foreach ($d in $dirs) { Remove-Item -Recurse $d }",
    "true && rm -rf build",
    "false || rm -rf build",
    "Get-ChildItem build -Recurse | Remove-Item",
    "gci -r build | rm -Force",
    "& git push --force",
    "(git push -f)",
    "$null = cat .env",
    "& { Set-Content .kiro\\hooks\\a.json x }",
]


@pytest.mark.parametrize("command", GROUPED)
def test_grouped_commands_are_seen(command: str, config: Path) -> None:
    """Covers hooks R1, R2, R3, R4."""
    assert denied(shell(command), config), command


def test_grouping_does_not_block_harmless_commands(config: Path) -> None:
    """Covers hooks R3."""
    for command in (
        "& { Get-ChildItem -Recurse src }",
        "(Get-Date)",
        "ls | ForEach-Object { $_.Name }",
        "$x = Get-Content README.md",
        "Get-ChildItem -Recurse src | Select-String foo",
    ):
        assert not denied(shell(command), config), command


# --- review item 3: interpreter code ---
INTERPRETER_ENV = [
    "uv run python -c \"print(open('.env').read())\"",
    "uv run -- python -c \"open('.env.local')\"",
    "python3.12 -c \"open('x/.env')\"",
    "python -c \"open('./.env')\"",
    "py -c \"open(r'C:\\\\p\\\\.env')\"",
    "node -e \"require('fs').readFileSync('.env')\"",
    "deno eval \"Deno.readTextFile('.env')\"",
    "ruby -e \"File.read('.env')\"",
    "perl -e 'open(F, \".env\")'",
    "pwsh -c \"Get-Content '.env'\"",
]


@pytest.mark.parametrize("command", INTERPRETER_ENV)
def test_env_access_in_interpreter_code(command: str, config: Path) -> None:
    """Covers hooks R1."""
    assert denied(shell(command), config), command


def test_interpreter_code_without_env_is_allowed(config: Path) -> None:
    """Covers hooks R1."""
    for command in (
        "uv run python -c \"print(open('.env.example').read())\"",
        "python -c \"open('.envrc')\"",
        "python -c \"print('hello')\"",
        'node -e "console.log(1)"',
        "python -c \"open('.venv/.env/x')\"",
    ):
        assert not denied(shell(command), config), command


# --- review item 4: relative paths and cd ---
def test_relative_file_tool_paths_resolve_against_the_tool_cwd(config: Path, repo: Path) -> None:
    """Covers hooks R4."""
    for cwd, path in (
        (repo / ".kiro" / "hooks", "a.md"),
        (repo / ".kiro" / "steering", "sub/a.md"),
        (repo / ".kiro", "agents/x.json"),
        (repo / ".kiro" / "agents", "../steering/a.md"),
    ):
        payload = tool("fs_write", {"command": "create", "path": path, "cwd": str(cwd)})
        assert denied(payload, config), (cwd, path)
    ok = tool("fs_write", {"command": "create", "path": "a.md", "cwd": str(repo / "src")})
    assert not denied(ok, config)
    assert not denied(
        tool("fs_write", {"path": "a.md", "cwd": str(repo / ".kiro" / "hooks")}, "necro-architect"),
        config,
    )


def test_relative_path_for_necro_role_uses_the_product_repo(config: Path) -> None:
    """Covers hooks R4."""
    payload = tool(
        "fs_write", {"command": "create", "path": ".kiro/steering/x.md", "file_text": "x"}
    )
    assert denied(payload, config)


def test_cd_into_protected_dir_then_write(config: Path, repo: Path) -> None:
    """Covers hooks R4."""
    for command in (
        "cd .kiro\\steering; Set-Content a.md x",
        "cd .kiro/hooks && echo x > a.json",
        "Set-Location .kiro; Set-Content agents\\a.md x",
        "pushd .kiro/agents; Out-File x.txt",
        "sl .kiro/steering; ni new.md",
        f"cd {repo / '.kiro' / 'steering'}; Set-Content a.md x",
    ):
        assert denied(shell(command), config), command


def test_cd_without_a_write_or_elsewhere_is_allowed(config: Path, repo: Path) -> None:
    """Covers hooks R4."""
    for command in (
        "cd .kiro/steering; cat necro-rules.md",
        "cd src; Set-Content a.py x",
        "Set-Location .kiro; Get-ChildItem",
    ):
        assert not denied(shell(command), config), command
    assert not denied(
        shell("cd .kiro/steering; Set-Content a.md x", role="necro-architect"), config
    )


# --- review item 6: ancestors ---
def test_move_rename_delete_of_protected_ancestors(config: Path, repo: Path) -> None:
    """Covers hooks R4."""
    kiro_dir = repo / ".kiro"
    for command in (
        "Move-Item .kiro old",
        f"Rename-Item {kiro_dir} x",
        f"Rename-Item -Path {kiro_dir} -NewName x",
        f"Move-Item -Path {kiro_dir / 'steering'} -Destination {repo / 'old'}",
        f"mv {kiro_dir / 'hooks'} {repo / 'old'}",
        f"move {repo} {repo.parent / 'moved'}",
        f"Remove-Item {kiro_dir / 'agents'}",
        f"rm {kiro_dir / 'agents' / 'a.json'}.bak {kiro_dir}",
    ):
        assert denied(shell(command), config), command
    assert not denied(shell("Move-Item .kiro old", role="necro-architect"), config)


def test_move_into_the_repo_is_allowed(config: Path, repo: Path) -> None:
    """Covers hooks R4."""
    for command in (
        f"Move-Item {repo / 'file.txt'} {repo}",
        f"mv a.txt {repo}",
        f"Rename-Item {repo / 'file.txt'} other.txt",
    ):
        assert not denied(shell(command), config), command


def test_recursive_copy_of_kiro_onto_an_ancestor(config: Path, repo: Path, tmp_path: Path) -> None:
    """Covers hooks R4."""
    other = tmp_path / "other"
    for command in (
        f"Copy-Item -Recurse {other / '.kiro'} {repo}",
        f"cp -r {other / '.kiro'} {repo}/",
        f"Copy-Item -Recurse {other / 'steering'} {repo / '.kiro'}",
        f"xcopy {other / '.kiro'} {repo} /s /e",
        f"robocopy {other / '.kiro'} {repo / '.kiro'} /E",
    ):
        assert denied(shell(command), config), command
    for command in (
        f"Copy-Item -Recurse {other / 'src'} {repo}",
        f"Copy-Item {other / 'a.md'} {repo}",
        f"cp -r {other / '.kiro'} {tmp_path / 'backup'}",
        f"Copy-Item {repo / '.kiro' / 'steering' / 'a.md'} {tmp_path / 'copy.md'}",
    ):
        assert not denied(shell(command), config), command


# --- review item 7 and 8: spawn calls ---
PM = "necro-pm"


def test_run_id_is_not_an_agent_name(config: Path) -> None:
    """Covers hooks R5."""
    for name in ("spawn_status", "spawn_continue", "spawn_steer", "spawn_release"):
        payload = tool(name, {"agent_id": "run-123", "task": "continue"}, PM)
        assert not denied(payload, config), name


def test_spawn_without_an_agent_is_denied_for_pm(config: Path) -> None:
    """Covers hooks R5."""
    for payload in (
        tool("spawn_run", {"task": "do it"}, PM),
        tool("spawn_run", {"tasks": ["a", "b"]}, PM),
        tool("spawn_run", {"tasks": [{"task": "a", "agent": "necro-builder"}, {"task": "b"}]}, PM),
        tool("spawn_sub_agents", {"agents": []}, PM),
        tool("invoke_sub_agent", {"prompt": "x"}, PM),
        tool("use_subagent", {"command": "InvokeSubagents"}, PM),
    ):
        code, stderr = run_guard(payload, config)
        assert code == 2, payload
        assert "must name the sub-agent" in stderr


def test_spawn_with_crew_or_backend_target_is_denied(config: Path) -> None:
    """Covers hooks R5."""
    for payload in (
        tool("spawn_run", {"task": "x", "agent": "necro-builder", "crew": "someone"}, PM),
        tool("spawn_run", {"task": "x", "agent": "necro-builder", "target_member": "m"}, PM),
        tool("spawn_run", {"task": "x", "agent": "necro-builder", "backend": "codex"}, PM),
    ):
        assert denied(payload, config), payload


def test_spawn_with_named_agents_and_other_roles_still_work(config: Path) -> None:
    """Covers hooks R5."""
    good = tool("spawn_run", {"tasks": [{"task": "a"}, {"task": "b"}], "agent": "necro-scout"}, PM)
    assert not denied(good, config)
    assert not denied(tool("spawn_run", {"task": "x"}, "necro-builder"), config)
    assert not denied(tool("spawn_run", {"task": "x"}, "kirocrew"), config)


# --- review item 9: cmd joined switches ---
def test_cmd_joined_switches(config: Path) -> None:
    """Covers hooks R3."""
    for command in (
        "rd /s/q build",
        "del /s/q *",
        "rmdir /S/Q build",
        "cmd /c rd /s/q build",
        'cmd /c "del /S/Q build"',
        "del /q/s build",
    ):
        assert denied(shell(command), config), command
    for command in ("del /q file.txt", "del /f file.txt", "rd emptydir"):
        assert not denied(shell(command), config), command


# --- notes: realpath, false positives, R3 scope ---
def test_path_key_uses_realpath_for_prefixes(tmp_path: Path) -> None:
    """Covers hooks R4."""
    target = tmp_path / "Real Dir"
    target.mkdir()
    assert lib.path_key(target) == lib.path_key(target / ".." / "Real Dir")
    if os.name == "nt":
        assert lib.path_key("\\\\?\\" + str(target)) == lib.path_key(target)


@pytest.mark.skipif(os.name != "nt", reason="needs Windows junctions and 8.3 names")
def test_junction_and_short_name_resolve_to_the_protected_dir(
    config: Path, repo: Path, tmp_path: Path
) -> None:
    """Covers hooks R4."""
    link = tmp_path / "alias"
    made = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(repo)],
        capture_output=True,
        check=False,
    )
    if made.returncode != 0:
        pytest.skip("cannot create a junction here")
    payload = tool(
        "fs_write", {"command": "create", "path": str(link / ".kiro" / "hooks" / "a.json")}
    )
    assert denied(payload, config)
    import ctypes

    buffer = ctypes.create_unicode_buffer(500)
    size = ctypes.windll.kernel32.GetShortPathNameW(str(repo), buffer, 500)  # type: ignore[attr-defined,unused-ignore]
    if size and buffer.value:
        short = Path(buffer.value) / ".kiro" / "hooks" / "a.json"
        assert denied(tool("fs_write", {"command": "create", "path": str(short)}), config)
    extended = "\\\\?\\" + str(repo / ".kiro" / "steering" / "a.md")
    assert denied(tool("fs_write", {"command": "create", "path": extended}), config)


def test_search_patterns_are_not_paths(config: Path) -> None:
    """Covers hooks R1."""
    for command in (
        'rg ".env" src',
        'grep -n ".env" x.py',
        "grep -rn '.env.local' src",
        'rg -e ".env" src',
        "rg --regexp=.env src",
        'findstr /i ".env" a.txt',
        'Select-String -Pattern ".env" a.txt',
        'sls ".env" a.txt',
        'rg -g "*.py" ".env" src',
    ):
        assert not denied(shell(command), config), command
    for command in (
        "rg foo .env",
        "grep foo .env.local",
        "Select-String -Pattern foo -Path .env",
        "findstr foo .env",
        'rg -g "**/.env" foo',
        "rg foo --include=.env",
        "Get-Content .env | Select-String foo",
    ):
        assert denied(shell(command), config), command


def test_search_tool_globs_and_titles(config: Path) -> None:
    """Covers hooks R1."""
    assert denied(tool("grep_search", {"query": "KEY", "includePattern": "**/.env"}), config)
    assert denied(tool("grep_search", {"query": "KEY", "includePattern": "**/.env.local"}), config)
    assert not denied(tool("grep_search", {"query": ".env", "includePattern": "**/*.py"}), config)
    assert not denied(tool("grep_search", {"query": ".env"}), config)
    title = {"tool_name": "Searching for '.env' in src", "agent_role": "necro-builder"}
    assert not denied(title, config)
    assert denied({"tool_name": "Reading C:/p/.env", "agent_role": "necro-builder"}, config)


def test_title_is_ignored_when_tool_input_exists(config: Path) -> None:
    """Covers hooks R1."""
    payload = tool("Running: cat .env", {"command": "ls"})
    assert not denied(payload, config)
    assert denied({"tool_name": "Running: cat .env"}, config)


def test_forced_delete_of_one_named_file_is_allowed(config: Path, repo: Path) -> None:
    """Covers hooks R3."""
    for command in (
        "rm -f one-file",
        "rm -f file.txt",
        "Remove-Item -Force x.txt",
        "del /f x.txt",
        "rm *.log",
    ):
        assert not denied(shell(command), config), command
    for command in (
        "rm -f *.txt",
        "rm -f build/*",
        "Remove-Item -Force *.txt",
        "Remove-Item -Force -Path build\\*.o",
        "del /f *.txt",
        "rm -r build",
        "rm --rec build",
        "Remove-Item build",
        "rm build",
        f"Remove-Item -Path {repo / 'build'}",
    ):
        assert denied(shell(command), config), command


def test_delete_tool_on_directory_still_denied(config: Path, repo: Path) -> None:
    """Covers hooks R3."""
    assert denied(tool("delete", {"path": str(repo / "build")}), config)
    assert not denied(tool("delete", {"path": str(repo / "file.txt")}), config)


# --- re-review: groups keep the outer arguments ---


def test_arguments_after_a_group_are_kept(config: Path, repo: Path) -> None:
    """Covers hooks R3."""
    for command in (
        "Remove-Item (Join-Path $repo 'build') -Recurse -Force",
        "rm $(pwd)/build -rf",
        "Remove-Item -Force (Join-Path $repo 'build')",
        "Remove-Item (Join-Path $repo 'build')",
        "(Get-Item x) | Remove-Item -Recurse",
        "powershell -Command \"Remove-Item (Join-Path $r 'x') -Recurse\"",
    ):
        assert denied(shell(command, cwd=str(repo)), config), command
    for command in (
        "Remove-Item (Join-Path $repo 'file.txt')",
        "Write-Host (Get-Date) -ForegroundColor Red",
        "rm $(pwd)/file.txt",
    ):
        assert not denied(shell(command, cwd=str(repo)), config), command


def test_group_string_literals_are_candidate_paths(config: Path, repo: Path) -> None:
    """Covers hooks R4."""
    for command in (
        "Set-Content -Path (Join-Path $repo '.kiro\\steering\\a.md') -Value x",
        'Set-Content (Join-Path $repo ".kiro/hooks/a.json") x',
        "Remove-Item (Join-Path $repo '.kiro') -Force",
        "Move-Item (Join-Path $repo '.kiro') old",
    ):
        assert denied(shell(command), config), command
    assert not denied(
        shell(
            "Set-Content -Path (Join-Path $repo '.kiro\\steering\\a.md') -Value x",
            "necro-architect",
        ),
        config,
    )
    assert not denied(shell("Set-Content -Path (Join-Path $repo 'src\\a.py') -Value x"), config)


def test_group_with_env_path_is_denied(config: Path) -> None:
    """Covers hooks R1."""
    assert denied(shell("Get-Content (Join-Path $repo '.env')"), config)
    assert not denied(shell("Get-Content (Join-Path $repo '.env.example')"), config)


# --- re-review: recursive copy into .kiro ---


def test_recursive_copy_into_kiro_whatever_the_source(config: Path, repo: Path) -> None:
    """Covers hooks R4."""
    kiro_dir = repo / ".kiro"
    for command in (
        f"robocopy C:\\tmp\\evil {kiro_dir} /E",
        f"xcopy C:\\tmp\\evil {kiro_dir} /s /e",
        f"Copy-Item -Recurse C:\\tmp\\evil\\* {kiro_dir}",
        f"cp -r /tmp/evil/. {kiro_dir.as_posix()}",
        f"cp -a /tmp/evil/. {kiro_dir.as_posix()}",
        f"cp -R /tmp/evil {kiro_dir / 'steering'}",
        f"Copy-Item -Recurse C:\\tmp\\evil {kiro_dir / 'hooks' / 'sub'}",
    ):
        assert denied(shell(command), config), command
    for command in (
        f"robocopy C:\\tmp\\evil {repo / 'src'} /E",
        f"cp -r /tmp/evil {repo / 'src'}",
        f"Copy-Item -Recurse C:\\tmp\\evil {repo}",
    ):
        assert not denied(shell(command), config), command
    assert not denied(shell(f"robocopy C:\\tmp\\evil {kiro_dir} /E", "necro-architect"), config)


# --- re-review: smaller notes ---


def test_grep_pattern_file_is_a_path(config: Path) -> None:
    """Covers hooks R1."""
    assert denied(shell("grep -f .env x.py"), config)
    assert denied(shell("rg --file .env.local src"), config)
    assert not denied(shell("grep -f patterns.txt x.py"), config)
    assert not denied(shell("grep -n .env x.py"), config)


def test_recursive_listing_only_counts_for_the_next_pipe(config: Path, repo: Path) -> None:
    """Covers hooks R3."""
    for command in (
        "ls -R; rm tmp.txt",
        "gci -Recurse src; Remove-Item x.txt",
        "ls -R && rm a.txt",
    ):
        assert not denied(shell(command, cwd=str(repo)), config), command
    for command in ("ls -R | rm tmp.txt", "Get-ChildItem -Recurse | Remove-Item"):
        assert denied(shell(command, cwd=str(repo)), config), command


def test_moving_an_ancestor_of_the_repo_is_denied(config: Path, repo: Path, tmp_path: Path) -> None:
    """Covers hooks R4."""
    for command in (
        f"Move-Item {repo.parent} {tmp_path / 'elsewhere'}",
        f"mv {repo.parent} /tmp/x",
        f"Rename-Item {repo.parent} renamed",
        f"Remove-Item {repo.parent}",
    ):
        assert denied(shell(command), config), command
    assert not denied(shell(f"Move-Item {repo.parent} {tmp_path / 'e'}", "necro-architect"), config)


def test_moving_the_worktree_root_is_denied(tmp_path: Path, repo: Path) -> None:
    """Covers hooks R4."""
    root = tmp_path / ".kirocrew-work"
    (root / "task-1" / ".kiro" / "steering").mkdir(parents=True)
    path = tmp_path / "wt.json"
    path.write_text(
        json.dumps({"product_repo": str(repo), "worktree_root": str(root)}), encoding="utf-8"
    )
    assert denied(shell(f"Move-Item {root} {tmp_path / 'gone'}"), path)
    assert denied(shell(f"Rename-Item {root / 'task-1'} other"), path)


# --- round 3: destination groups, read-only sources, unprotected .kiro, unresolved paths ---


def test_recursive_copy_destination_built_in_a_group(config: Path, repo: Path) -> None:
    """Covers hooks R4."""
    for command in (
        "robocopy C:\\tmp\\evil (Join-Path $repo '.kiro') /E",
        "Copy-Item -Recurse C:\\tmp\\evil -Destination (Join-Path $repo '.kiro')",
        "Copy-Item -Recurse C:\\tmp\\evil (Join-Path $repo '.kiro\\hooks')",
        "xcopy C:\\tmp\\evil (Join-Path $repo '.kiro\\steering') /s /e",
        "cp -r /tmp/evil $(pwd)/.kiro/agents",
    ):
        assert denied(shell(command), config), command
    architect = shell("robocopy C:\\tmp\\evil (Join-Path $repo '.kiro') /E", "necro-architect")
    assert not denied(architect, config)
    assert not denied(shell("robocopy C:\\tmp\\evil (Join-Path $repo 'src') /E"), config)


def test_only_the_destination_group_counts_as_written(config: Path) -> None:
    """Covers hooks R4."""
    for command in (
        "Copy-Item (Join-Path $repo '.kiro\\steering\\a.md') C:\\backup\\a.md",
        "Copy-Item -Path (Join-Path $repo '.kiro\\steering\\a.md') -Destination C:\\backup",
        "Set-Content out.md -Value (Get-Content '.kiro/steering/a.md')",
        "Set-Content -Path out.md -Value (Get-Content '.kiro/hooks/a.json')",
        "cp $(cat .kiro/steering/a.md) out.md",
    ):
        assert not denied(shell(command), config), command
    assert denied(shell("Copy-Item a.md (Join-Path $repo '.kiro\\steering\\a.md')"), config)
    assert denied(shell("Set-Content (Join-Path $repo '.kiro\\agents\\a.json') -Value x"), config)


def test_recursive_copy_rule_is_limited_to_protected_roots(
    config: Path, repo: Path, tmp_path: Path
) -> None:
    """Covers hooks R4."""
    home_kiro = tmp_path / "home" / ".kiro"
    other_kiro = tmp_path / "other-project" / ".kiro"
    for command in (
        f"Copy-Item -Recurse C:\\tmp\\x {home_kiro / 'agents'}",
        f"cp -r /tmp/x {home_kiro}",
        f"robocopy C:\\tmp\\x {other_kiro / 'steering'} /E",
        f"Copy-Item -Recurse C:\\tmp\\x {repo / '.kiro' / 'specs'}",
        f"cp -r /tmp/x {repo / '.kiro' / 'settings'}",
        f"xcopy C:\\tmp\\x {repo / '.kiro' / 'specs' / 'a'} /s /e",
    ):
        assert not denied(shell(command), config), command
    for command in (
        f"cp -r /tmp/x {repo / '.kiro'}",
        f"cp -r /tmp/x {repo / '.kiro' / 'steering' / 'sub'}",
        f"robocopy C:\\tmp\\x {repo / '.kiro' / 'hooks'} /E",
    ):
        assert denied(shell(command), config), command


def test_unresolved_variable_or_group_paths_are_denied(config: Path) -> None:
    """Covers hooks R4."""
    for command in (
        "Set-Content $repo\\.kiro\\steering\\a.md x",
        "Set-Content -Path $repo/.kiro/hooks/a.json -Value x",
        "echo x > $repo\\.kiro\\steering\\a.md",
        "echo x > $(pwd)/.kiro/steering/a.md",
        "Out-File $env:REPO\\.kiro\\agents\\a.json",
        "Move-Item $repo\\.kiro\\steering\\a.md C:\\backup",
        "Remove-Item $repo\\.kiro\\hooks\\a.json",
        "Copy-Item -Recurse C:\\tmp\\evil $repo\\.kiro",
    ):
        assert denied(shell(command), config), command
    for command in (
        "Set-Content $repo\\.kiro\\specs\\a.md x",
        "Set-Content $repo\\src\\a.py x",
        "echo x > $repo\\notes.txt",
        "Get-Content $repo\\.kiro\\steering\\a.md",
    ):
        assert not denied(shell(command), config), command
    assert not denied(
        shell("Set-Content $repo\\.kiro\\steering\\a.md x", "necro-architect"), config
    )
