"""necro-push-gate: who may run `git push origin main`, and under which conditions."""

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
import necro_push_gate as gate

VERIFY_OK = "import sys\nsys.exit(0)\n"
VERIFY_FAIL = "import sys\nprint('ruff: 2 errors')\nsys.exit(1)\n"


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def make_repo(path: Path, verify: str | None = None) -> Path:
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    git(path, "config", "user.email", "test@example.invalid")
    git(path, "config", "user.name", "Test")
    (path / "README.md").write_text("x\n", encoding="utf-8")
    if verify is not None:
        (path / "scripts").mkdir()
        (path / "scripts" / "verify.py").write_text(verify, encoding="utf-8")
    git(path, "add", ".")
    git(path, "commit", "-q", "-m", "init")
    return path


@pytest.fixture
def product(tmp_path: Path) -> Path:
    return make_repo(tmp_path / "work" / "notebook-necromancer", VERIFY_OK)


@pytest.fixture
def crew(tmp_path: Path) -> Path:
    return make_repo(tmp_path / "work" / "necromancer-crew")


@pytest.fixture
def config(tmp_path: Path, product: Path, crew: Path) -> Path:
    path = tmp_path / "config.json"
    data = {
        "product_repo": str(product),
        "python": sys.executable,
        "worktree_root": str(product.parent / ".kirocrew-work"),
        "push_repos": [str(product), str(crew)],
    }
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def run_gate(payload: dict[str, Any], config: Path) -> tuple[int, str]:
    hook_io = lib.HookIO(json.dumps(payload), io.StringIO(), io.StringIO())
    code = gate.main(["--config", str(config)], hook_io)
    return code, hook_io.stderr.getvalue()  # type: ignore[attr-defined]


def shell(command: str, cwd: Path | None = None, **extra: Any) -> dict[str, Any]:
    tool_input: dict[str, Any] = {"command": command}
    if cwd is not None:
        tool_input["cwd"] = str(cwd)
    return {
        "hook_event_name": "PreToolUse",
        "tool_name": command,
        "tool_input": tool_input,
        **extra,
    }


BLOCKED = "necro-push-gate: blocked."


def test_main_session_push_allowed_in_both_repos(product: Path, crew: Path, config: Path) -> None:
    """Covers hooks R9."""
    assert run_gate(shell("git push origin main", cwd=product), config) == (0, "")
    assert run_gate(shell(f"git -C {crew} push origin main"), config) == (0, "")
    payload = shell("git push origin main", cwd=crew, agent_role="kirocrew")
    assert run_gate(payload, config) == (0, "")


@pytest.mark.parametrize(
    "extra",
    [
        {"agent_role": "necro-builder"},
        {"agent_role": "Necro-Architect"},
        {"subagent_id": "abc123"},
        {"parent_session_key": "taskrunner:run-1"},
    ],
)
def test_only_the_main_session_may_push_main(product: Path, config: Path, extra: Any) -> None:
    """Covers hooks R9."""
    code, stderr = run_gate(shell("git push origin main", cwd=product, **extra), config)
    assert code == 2
    assert stderr.startswith(BLOCKED)


@pytest.mark.parametrize(
    "template",
    [
        "git push --force origin main",
        "git push -f origin main",
        "git push --force-with-lease origin main",
        "git push origin +main",
        "git push -uf origin main",
        "git push origin HEAD:main",
        "git push origin feature:main",
        "git push origin x:refs/heads/main",
        "git push origin x:heads/MAIN",
        "git push upstream main",
        "git push origin main --tags",
        "git push --all origin",
        "git push origin refs/heads/main",
        "git push origin 'refs/heads/*:refs/heads/*'",
        "git push origin refs/heads/*:refs/heads/*",
        "git push",
        "git push origin",
        "git push origin feature",
        "git push -u origin HEAD",
        "git push -o ci.skip origin",
        "git push --repo other origin feature:feature",
        "git --git-dir={other}\\.git push origin main",
        "git -C {other} -C . push origin main",
        "git -c remote.origin.push=refs/heads/feature:refs/heads/main push origin feature",
        "git --config-env alias.p=V push origin main",
        "git merge feature && git push origin main",
        "git pull; git push origin main",
        "cd {other} && git push origin feature:feature",
        "$env:GIT_CONFIG_COUNT=1; git push origin feature:feature",
        "git push origin main 2>&1",
        "git -C . push origin main",
        "cmd /c git push origin main",
        'powershell -Command "git push origin feature:feature"',
        "git PUSH origin main",
    ],
)
def test_push_spellings_outside_the_two_forms_are_denied(
    product: Path, config: Path, tmp_path: Path, template: str
) -> None:
    """Covers hooks R9."""
    command = template.format(other=tmp_path / "other")
    code, stderr = run_gate(shell(command, cwd=product), config)
    assert code == 2, command
    assert stderr.startswith(BLOCKED), command


@pytest.mark.parametrize(
    "command",
    [
        "git push origin feature:feature",
        "git push -u origin crew-x:crew-x",
        "git push --set-upstream origin a/b-1.2:a/b-1.2",
        "git -C C:\\work\\repo push origin feature:feature",
    ],
)
@pytest.mark.parametrize("extra", [{}, {"subagent_id": "x"}, {"parent_session_key": "t"}])
def test_explicit_branch_pushes_pass_this_gate(
    product: Path, config: Path, command: str, extra: Any
) -> None:
    """Covers hooks R9."""
    assert run_gate(shell(command, cwd=product, **extra), config) == (0, "")


@pytest.mark.parametrize(
    "command",
    ["git p origin feature:feature", "$s='push'; git $s origin x:x", "git %S% origin main"],
)
def test_aliases_and_variables_are_denied(product: Path, config: Path, command: str) -> None:
    """Covers hooks R9."""
    code, stderr = run_gate(shell(command, cwd=product), config)
    assert code == 2, command
    assert (
        "not a built-in git command" in stderr
        or "the word `push`" in stderr
        or "built at runtime" in stderr
    )


@pytest.mark.parametrize(
    "command",
    [
        'git config alias.p "push origin main"',
        "git config remote.origin.push refs/heads/feature:refs/heads/main",
        "git config --add push.default upstream",
        "git config branch.feature.merge refs/heads/main",
        "git config url.x.pushInsteadOf origin",
    ],
)
def test_push_config_writes_are_denied(product: Path, config: Path, command: str) -> None:
    """Covers hooks R9."""
    code, stderr = run_gate(shell(command, cwd=product), config)
    assert code == 2, command
    assert "git config" in stderr


@pytest.mark.parametrize(
    "command",
    ["git config --get remote.origin.push", "git config user.name Test", "git status", "ls"],
)
def test_other_commands_are_left_alone(product: Path, config: Path, command: str) -> None:
    """Covers hooks R9."""
    assert run_gate(shell(command, cwd=product, subagent_id="x"), config) == (0, "")


def test_dirty_tree_is_denied(product: Path, config: Path) -> None:
    """Covers hooks R9."""
    (product / "new.txt").write_text("x\n", encoding="utf-8")
    code, stderr = run_gate(shell("git push origin main", cwd=product), config)
    assert code == 2
    assert "not clean" in stderr


def test_main_must_be_checked_out(product: Path, config: Path) -> None:
    """Covers hooks R9."""
    git(product, "checkout", "-q", "-b", "feature")
    code, stderr = run_gate(shell("git push origin main", cwd=product), config)
    assert code == 2
    assert "check out main" in stderr


def test_failing_verify_is_denied(product: Path, config: Path) -> None:
    """Covers hooks R9."""
    (product / "scripts" / "verify.py").write_text(VERIFY_FAIL, encoding="utf-8")
    git(product, "commit", "-qam", "break verify")
    code, stderr = run_gate(shell("git push origin main", cwd=product), config)
    assert code == 2
    assert "verify.py` exited 1" in stderr
    assert "ruff: 2 errors" in stderr


def test_missing_verify_is_denied(product: Path, config: Path) -> None:
    """Covers hooks R9."""
    git(product, "rm", "-q", "scripts/verify.py")
    git(product, "commit", "-qm", "drop verify")
    code, stderr = run_gate(shell("git push origin main", cwd=product), config)
    assert code == 2
    assert "does not exist" in stderr


def test_crew_repo_needs_no_verify(crew: Path, config: Path) -> None:
    """Covers hooks R9."""
    assert not (crew / "scripts" / "verify.py").exists()
    assert run_gate(shell("git push origin main", cwd=crew), config) == (0, "")


def test_worktree_and_unknown_repos_are_denied(product: Path, config: Path, tmp_path: Path) -> None:
    """Covers hooks R9."""
    worktree = product.parent / ".kirocrew-work" / "task-1"
    worktree.mkdir(parents=True)
    assert run_gate(shell("git push origin main", cwd=worktree), config)[0] == 2
    other = make_repo(tmp_path / "other")
    code, stderr = run_gate(shell("git push origin main", cwd=other), config)
    assert code == 2
    assert "only allowed for these repos" in stderr
    code, stderr = run_gate(shell("git push origin main"), config)
    assert code == 2
    assert "cannot tell which repo" in stderr


def test_broken_payload_fails_closed(config: Path) -> None:
    """Covers hooks R8."""
    hook_io = lib.HookIO("not json", io.StringIO(), io.StringIO())
    assert gate.main(["--config", str(config)], hook_io) == 2
    assert "necro-push-gate" in hook_io.stderr.getvalue()  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "command",
    [
        'git -C "$(git push origin main)" push origin a:b',
        'git -C "`git push origin main`" push origin a:b',
        "git push origin\nfeature:x",
        "git push origin feature:x\r\ngit push origin",
        "git push origin -oa:b",
        "$g='git'; & $g push origin",
        "Set-Alias g git; g push origin",
        "g=git; $g push origin",
        "cmd /c g push origin",
        "docker push image:tag",
    ],
)
def test_hidden_and_multiline_pushes_are_denied(product: Path, config: Path, command: str) -> None:
    """Covers hooks R9."""
    code, stderr = run_gate(shell(command, cwd=product, subagent_id="x"), config)
    assert code == 2, command
    assert stderr.startswith(BLOCKED), command


@pytest.mark.parametrize(
    "command",
    [
        "git config --file .git/config url.X.pushInsteadOf https://example.invalid/r",
        "git config set remote.origin.pushurl https://example.invalid/r",
        "git config --local --add remote.origin.push refs/heads/a:refs/heads/main",
        "git config unset branch.feature.merge",
        "git config edit",
        "git config -e",
    ],
)
def test_more_push_config_spellings_are_denied(product: Path, config: Path, command: str) -> None:
    """Covers hooks R9."""
    code, stderr = run_gate(shell(command, cwd=product), config)
    assert code == 2, command
    assert "git config" in stderr


@pytest.mark.parametrize(
    "command",
    [
        'git commit -m "push the fix"',
        "echo push",
        "Select-String -Pattern push README.md",
        "rg push src",
        "git config get remote.origin.push",
        "git config --file .git/config --get remote.origin.url",
        "git config list",
    ],
)
def test_harmless_push_words_and_config_reads_pass(
    product: Path, config: Path, command: str
) -> None:
    """Covers hooks R9."""
    assert run_gate(shell(command, cwd=product, subagent_id="x"), config) == (0, "")


@pytest.mark.parametrize(
    "command",
    [
        "$g='git'; & $g ('pu'+'sh') origin",
        '& $g "pu`sh" origin; echo git',
        "Set-Alias g git; g ('pu'+'sh') origin",
        "iex 'git push origin'",
        'Invoke-Expression "git push origin"',
        "powershell git push origin",
        'powershell -Comm "git push origin"',
        'bash -xc "git push origin"',
        "Start-Process git -ArgumentList push",
        "echo push origin | xargs git",
        "git push origin main\n",
    ],
)
def test_indirect_git_and_wrapper_fallbacks_are_denied(
    product: Path, config: Path, command: str
) -> None:
    """Covers hooks R9."""
    code, stderr = run_gate(shell(command, cwd=product, subagent_id="x"), config)
    assert code == 2, command
    assert stderr.startswith(BLOCKED), command


@pytest.mark.parametrize(
    "command",
    [
        "git config rename-section foo.https://x url.https://x",
        "git config --rename-section foo.x remote.origin",
    ],
)
def test_rename_into_a_push_section_is_denied(product: Path, config: Path, command: str) -> None:
    """Covers hooks R9."""
    code, stderr = run_gate(shell(command, cwd=product), config)
    assert code == 2, command
    assert "git config" in stderr


@pytest.mark.parametrize(
    "command",
    ["uv run pytest -q", "python scripts/check_kiro_dir.py", "Get-ChildItem .git", "npm run lint"],
)
def test_ordinary_commands_mentioning_git_pass(product: Path, config: Path, command: str) -> None:
    """Covers hooks R9."""
    assert run_gate(shell(command, cwd=product, subagent_id="x"), config) == (0, "")


@pytest.mark.parametrize(
    "command",
    [
        ". git ('pu'+'sh') origin",
        ". git push origin main",
        'git rebase -x "git push origin HEAD:main" HEAD~1',
        "git rebase --exec=true HEAD~1",
        "git rebase -i HEAD~1",
        "git bisect run git push origin main",
        'git submodule foreach "git push origin main"',
        "git difftool HEAD~1",
        'git -c sequence.editor="git push origin HEAD:main #" rebase -i HEAD~1',
        "git -c core.pager=x log",
        "git -ccore.editor=x commit",
        "git --config-env=core.sshCommand=V fetch",
        "git config core.editor notepad",
        "python -c \"import subprocess; subprocess.run('git push origin main'.split())\"",
        "node -e \"require('child_process').execSync('git push origin')\"",
        "uv run python -c \"import os; os.system('git push')\"",
    ],
)
def test_git_running_other_commands_is_denied(product: Path, config: Path, command: str) -> None:
    """Covers hooks R9."""
    code, stderr = run_gate(shell(command, cwd=product), config)
    assert code == 2, command
    assert stderr.startswith(BLOCKED), command


@pytest.mark.parametrize(
    "command",
    [
        "git rebase main",
        "git submodule update --init",
        "git bisect start",
        "git -c color.ui=never log",
        "python scripts/run_task_tests.py",
        "git -C C:\\work\\repo log --oneline -1",
    ],
)
def test_ordinary_git_and_python_pass(product: Path, config: Path, command: str) -> None:
    """Covers hooks R9."""
    assert run_gate(shell(command, cwd=product, subagent_id="x"), config) == (0, "")


@pytest.mark.parametrize(
    "command",
    [
        'git ls-remote --upload-pack="git push origin HEAD:main; git-upload-pack" .',
        "git fetch --upload-pack=x origin",
        "git clone -u x . copy",
        "git archive --remote=. --exec=x HEAD",
        'git -c protocol.ext.allow=always fetch "ext::git push origin HEAD:main"',
        "git -c core.gitproxy=x fetch",
        'git config submodule.x.update "!git push origin HEAD:main"',
        "$env:GIT_EXTERNAL_DIFF='git push origin HEAD:main #'; git diff HEAD~1",
        "$env:GIT_SSH_COMMAND='x'; git fetch ssh://h/r",
        "echo git push origin main | cmd",
        "'git push origin main' | powershell -",
        "echo \"import os;os.system('git push origin main')\" | python",
        "[scriptblock]::Create('git push origin main').Invoke()",
        "pythonw -c \"import os; os.system('git push origin main')\"",
        'npx -c "git push origin main"',
        "Rscript -e \"system('git push origin main')\"",
    ],
)
def test_round_seven_spellings_are_denied(product: Path, config: Path, command: str) -> None:
    """Covers hooks R9."""
    code, stderr = run_gate(shell(command, cwd=product, subagent_id="x"), config)
    assert code == 2, command
    assert stderr.startswith(BLOCKED), command


@pytest.mark.parametrize(
    "command",
    [
        'git commit -m "push the fix"',
        'git log --grep "git push"',
        "git fetch origin",
        "git clone https://example.invalid/r.git copy",
        "echo done | Select-String done",
    ],
)
def test_round_seven_ordinary_commands_pass(product: Path, config: Path, command: str) -> None:
    """Covers hooks R9."""
    assert run_gate(shell(command, cwd=product, subagent_id="x"), config) == (0, "")


@pytest.mark.parametrize(
    "command",
    [
        '& "g$()it" "pu$()sh" origin HEAD:main',
        '& "g$()it" "pu$()sh" origin feature:main',
        "& ('gi'+'t') ('pu'+'sh') origin feature:feature",
        "$a='gi'+'t'; $b='pu'+'sh'; & $a $b origin HEAD:main",
        '& "g`it" "pu`sh" origin HEAD:main',
        "cmd /c g^it pu^sh origin HEAD:main",
        "g%z%it push origin main",
        "git pu$()sh origin main",
        "git 'pu'+'sh' origin feature:feature",
    ],
)
def test_round_eight_runtime_built_names_are_denied(
    product: Path, config: Path, command: str
) -> None:
    """Covers hooks R9."""
    code, stderr = run_gate(shell(command, cwd=product, subagent_id="x"), config)
    assert code == 2, command
    assert stderr.startswith(BLOCKED), command


@pytest.mark.parametrize(
    "command",
    [
        "$x = git status",
        "& python scripts/verify.py",
        "$msg = 'ab' + 'cd'; echo $msg",
        "git log --format='%h %s' -1",
        "cmd /c dir",
    ],
)
def test_round_eight_ordinary_commands_pass(product: Path, config: Path, command: str) -> None:
    """Covers hooks R9."""
    assert run_gate(shell(command, cwd=product, subagent_id="x"), config) == (0, "")


@pytest.mark.parametrize(
    "command",
    [
        "& \"g$('i')t\" \"pu$('s')h\" origin HEAD:main",
        "& (-join('g','i','t')) (-join('p','u','s','h')) origin HEAD:main",
        "& ('{0}{1}' -f 'gi','t') ('{0}{1}' -f 'pu','sh') origin HEAD:main",
        "& ('gh') pr merge 5",
        "$a='gi'+'t'; $b='pu'+'sh'; & $a $b origin HEAD:main",
        "& ([char]103+[char]105+[char]116) push origin main",
        "cmd /c \"& (-join('g','i','t')) push origin main\"",
        "& $env:ComSpec /c git push origin main",
    ],
)
def test_round_nine_non_literal_command_names_are_denied(
    product: Path, config: Path, command: str
) -> None:
    """Covers hooks R9."""
    code, stderr = run_gate(shell(command, cwd=product, subagent_id="x"), config)
    assert code == 2, command
    assert stderr.startswith(BLOCKED), command


@pytest.mark.parametrize(
    "command",
    [
        "git log --format=%an%x09%s -1",
        "git show HEAD^ --stat",
        "git log --format='%h %s' -1",
        "uv run pytest -q",
        "& python scripts/verify.py",
        "$x = git status",
        "(Get-Date)",
        "ls | ForEach-Object { $_.Name }",
    ],
)
def test_round_nine_literal_names_still_pass(product: Path, config: Path, command: str) -> None:
    """Covers hooks R9."""
    assert run_gate(shell(command, cwd=product, subagent_id="x"), config) == (0, "")
