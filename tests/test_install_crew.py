"""install_crew.py: merge safety, idempotence, dry run, skills and rendered commands."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import install_crew as ic  # noqa: E402

ORCA = [
    {
        "name": f"orca-agent-status-{event}",
        "trigger": event,
        "action": {"type": "command", "command": "C:/Users/x/.orca/agent-hooks/kiro-hook.cmd"},
        "timeout": 10,
    }
    for event in ("SessionStart", "PreToolUse", "PostToolUse")
]
FOREIGN_ENTRY = {
    "id": "user-1",
    "name": "My hook",
    "event": "Stop",
    "matcher": "",
    "command": "echo hi",
    "timeout": 5,
    "enabled": False,
    "run_count": 7,
}


@pytest.fixture
def product(tmp_path: Path) -> Path:
    path = tmp_path / "product"
    path.mkdir()
    return path


@pytest.fixture
def home(tmp_path: Path) -> Path:
    return tmp_path / "my home"  # a space on purpose: the rendered commands must be quoted


@pytest.fixture(autouse=True)
def no_skills(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    skills = tmp_path / "skills-src"
    skills.mkdir()
    monkeypatch.setattr(ic, "SKILLS_SOURCE", skills)
    return skills


def run_install(home: Path, product: Path, *extra: str) -> int:
    return ic.main(
        ["--home", str(home), "--product-repo", str(product), "--python", sys.executable, *extra]
    )


def write_hooks(home: Path, data: object) -> Path:
    path = home / "hooks.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def test_fresh_install(home: Path, product: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Covers install R1, R5."""
    assert run_install(home, product) == 0
    data = load(home / "hooks.json")
    ids = [h["id"] for h in data["hooks"]]
    assert ids == ["necro-guard"]
    guard = data["hooks"][0]
    assert guard["event"] == "PreToolUse"
    assert guard["matcher"] == "*"
    assert guard["enabled"] is True
    assert "script" not in guard
    script_dir = home / "necromancer" / "hooks"
    assert str(script_dir / "necro_guard.py") in guard["command"]
    assert guard["command"].startswith('"') or os.name != "nt"
    config = load(script_dir / "config.json")
    assert config["product_repo"] == str(product)
    assert config["state_dir"] == str(script_dir)
    assert "pm_subagents" not in config
    assert "push_repos" not in config
    for name in (
        "necro_hooklib.py",
        "necro_guard.py",
    ):
        assert (script_dir / name).is_file()
    assert "Restart Kiro Crew" in capsys.readouterr().out


def test_merge_keeps_foreign_entries_and_keys(home: Path, product: Path) -> None:
    """Covers install R1."""
    original = {
        "hooks": [*ORCA, FOREIGN_ENTRY, "not-an-object", 5, {"no_id": True}],
        "ctx-abc123": {"secret": "s", "events": ["x"]},
        "webhooks": {"a": 1},
    }
    path = write_hooks(home, original)
    assert run_install(home, product) == 0
    data = load(path)
    assert data["hooks"][: len(original["hooks"])] == original["hooks"]
    assert [h["id"] for h in data["hooks"][len(original["hooks"]) :]] == [
        "necro-guard",
    ]
    assert data["ctx-abc123"] == original["ctx-abc123"]
    assert data["webhooks"] == original["webhooks"]
    assert list(data)[:3] == ["hooks", "ctx-abc123", "webhooks"]


def test_idempotent_and_user_state_survives(home: Path, product: Path) -> None:
    """Covers install R1, R2."""
    path = write_hooks(home, {"hooks": [FOREIGN_ENTRY]})
    assert run_install(home, product) == 0
    first = path.read_bytes()
    backup = path.with_name("hooks.json.necro-backup")
    assert json.loads(backup.read_text(encoding="utf-8")) == {"hooks": [FOREIGN_ENTRY]}
    # the user disabled our hook and Crew counted runs; a re-install must keep both
    data = load(path)
    data["hooks"][1]["enabled"] = False
    data["hooks"][1]["run_count"] = 4
    data["hooks"][1]["command"] = "stale command"
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    assert run_install(home, product) == 0
    again = load(path)
    assert again["hooks"][1]["enabled"] is False
    assert again["hooks"][1]["run_count"] == 4
    assert again["hooks"][1]["command"] != "stale command"
    assert json.loads(backup.read_text(encoding="utf-8")) == {"hooks": [FOREIGN_ENTRY]}  # once
    second = path.read_bytes()
    assert run_install(home, product) == 0
    assert path.read_bytes() == second
    assert first != b""


def test_dry_run_writes_nothing(
    home: Path, product: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Covers install R2."""
    assert run_install(home, product, "--dry-run") == 0
    assert not home.exists()
    out = capsys.readouterr().out
    assert "+++" in out
    assert "necro-guard" in out
    assert "dry run: nothing was written" in out
    path = write_hooks(home, {"hooks": [FOREIGN_ENTRY]})
    before = path.read_bytes()
    assert run_install(home, product, "--dry-run") == 0
    assert path.read_bytes() == before
    assert not (home / "necromancer").exists()


def test_unparseable_hooks_file_is_left_alone(
    home: Path, product: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Covers install R1."""
    home.mkdir()
    path = home / "hooks.json"
    path.write_text("{ not json", encoding="utf-8")
    assert run_install(home, product) == 1
    assert path.read_text(encoding="utf-8") == "{ not json"
    assert "left untouched" in capsys.readouterr().err
    path.write_text(json.dumps({"hooks": "oops"}), encoding="utf-8")
    assert run_install(home, product) == 1
    assert load(path) == {"hooks": "oops"}


def test_missing_product_repo_aborts(home: Path, tmp_path: Path) -> None:
    """Covers install R3."""
    assert run_install(home, tmp_path / "nope") == 1
    assert not home.exists()


def test_selftest_failure_aborts_before_writing(
    home: Path, product: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Covers install R3."""
    monkeypatch.setattr(ic, "selftest_cases", lambda hook_id: [("{}", 99)])
    assert run_install(home, product) == 1
    assert not home.exists()
    assert "self-test failed" in capsys.readouterr().err


def test_rendered_commands_run_through_the_shell(home: Path, product: Path) -> None:
    """Covers install R3, R5."""
    assert run_install(home, product) == 0
    commands = {h["id"]: h["command"] for h in load(home / "hooks.json")["hooks"]}
    block = {"tool_name": "Running: x", "tool_input": {"command": "git push --force"}}
    result = ic.run_command_line(commands["necro-guard"], json.dumps(block))
    assert result.returncode == 2
    assert "force" in result.stderr
    ok = ic.run_command_line(commands["necro-guard"], json.dumps({"tool_name": "Reading a"}))
    assert ok.returncode == 0
    env = {"tool_name": "Reading .env", "tool_input": {"path": ".env"}}
    assert ic.run_command_line(commands["necro-guard"], json.dumps(env)).returncode == 2
    bad = ic.run_command_line(commands["necro-guard"], "not json")
    assert bad.returncode == 2
    assert "necro-guard" in bad.stderr


def test_render_command_rejects_unsafe_paths(tmp_path: Path) -> None:
    """Covers install R3."""
    with pytest.raises(ic.InstallError):
        ic.render_command(sys.executable, tmp_path / 'a"b.py')


def test_skills_copied_and_foreign_skills_untouched(
    home: Path, product: Path, no_skills: Path
) -> None:
    """Covers install R4."""
    (no_skills / "necro-demo").mkdir()
    (no_skills / "necro-demo" / "SKILL.md").write_text("---\nname: necro-demo\n---\n", "utf-8")
    (no_skills / "necro-demo" / "ref").mkdir()
    (no_skills / "necro-demo" / "ref" / "a.md").write_text("a", "utf-8")
    (no_skills / "empty-dir").mkdir()
    foreign = home / "skills" / "other-skill"
    foreign.mkdir(parents=True)
    (foreign / "SKILL.md").write_text("mine", "utf-8")
    clash = home / "skills" / "necro-clash"
    clash.mkdir()
    (clash / "SKILL.md").write_text("user's own", "utf-8")
    (no_skills / "necro-clash").mkdir()
    (no_skills / "necro-clash" / "SKILL.md").write_text("ours", "utf-8")

    assert run_install(home, product) == 0
    assert (home / "skills" / "necro-demo" / "SKILL.md").is_file()
    assert (home / "skills" / "necro-demo" / "ref" / "a.md").read_text("utf-8") == "a"
    assert (foreign / "SKILL.md").read_text("utf-8") == "mine"
    assert (clash / "SKILL.md").read_text("utf-8") == "user's own"
    assert not (home / "skills" / "empty-dir").exists()
    assert run_install(home, product) == 0  # idempotent: our own folder is refreshed in place


def test_empty_skills_dir_is_skipped_with_message(
    home: Path, product: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Covers install R4."""
    assert run_install(home, product) == 0
    assert "nothing to install" in capsys.readouterr().out
    assert not (home / "skills").exists()


def test_lock_is_released(home: Path) -> None:
    """Covers install R1."""
    path = home / "hooks.json"
    with ic.locked(path):
        pass
    with ic.locked(path):  # a second acquire works only if the first was released
        assert (home / "hooks.json.lock").exists()


def test_lock_blocks_a_second_holder(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Covers install R1."""
    path = home / "hooks.json"
    monkeypatch.setattr(ic, "LOCK_TIMEOUT_SECONDS", 0.3)
    code = (
        "import sys, time; sys.path.insert(0, sys.argv[1]); import install_crew as ic; "
        "from pathlib import Path; p = Path(sys.argv[2]); "
        "cm = ic.locked(p); cm.__enter__(); print('held', flush=True); time.sleep(5)"
    )
    holder = subprocess.Popen(
        [sys.executable, "-c", code, str(SCRIPTS), str(path)],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout is not None
        assert holder.stdout.readline().strip() == "held"
        with pytest.raises(ic.InstallError, match="could not lock"), ic.locked(path):
            pass
    finally:
        holder.kill()
        holder.wait()


def test_config_has_worktree_root(home: Path, product: Path) -> None:
    """Covers install R5."""
    assert run_install(home, product) == 0
    config = load(home / "necromancer" / "hooks" / "config.json")
    assert config["worktree_root"] == str(product.parent / ".kirocrew-work")
    assert ic.worktree_root_for(product) == product.parent / ".kirocrew-work"


def test_base_python_outside_venv_is_sys_executable(monkeypatch: pytest.MonkeyPatch) -> None:
    """Covers install R5."""
    monkeypatch.setattr(sys, "base_prefix", sys.prefix)
    assert ic.base_python() == sys.executable


def test_base_python_in_venv_prefers_base_executable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Covers install R5."""
    base = tmp_path / "base" / "python.exe"
    base.parent.mkdir()
    base.write_text("", encoding="utf-8")
    venv = tmp_path / "venv"
    venv.mkdir()
    monkeypatch.setattr(sys, "prefix", str(venv))
    monkeypatch.setattr(sys, "base_prefix", str(tmp_path / "base"))
    monkeypatch.setattr(sys, "_base_executable", str(base), raising=False)
    assert ic.base_python() == str(base)


def test_base_python_in_venv_falls_back_to_pyvenv_cfg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Covers install R5."""
    name = "python.exe" if os.name == "nt" else "python3"
    base_dir = tmp_path / "base"
    base_dir.mkdir()
    (base_dir / name).write_text("", encoding="utf-8")
    venv = tmp_path / "venv"
    venv.mkdir()
    (venv / "pyvenv.cfg").write_text(f"home = {base_dir}\nversion = 3.12\n", encoding="utf-8")
    monkeypatch.setattr(sys, "prefix", str(venv))
    monkeypatch.setattr(sys, "base_prefix", str(base_dir))
    monkeypatch.setattr(sys, "_base_executable", str(tmp_path / "gone.exe"), raising=False)
    assert ic.base_python() == str(base_dir / name)


def test_resolve_python_override_wins(tmp_path: Path) -> None:
    """Covers install R5."""
    assert ic.resolve_python(str(tmp_path / "x.exe")) == str(tmp_path / "x.exe")


def test_dry_run_diff_never_prints_foreign_top_level_keys(
    home: Path, product: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Covers install R2."""
    write_hooks(home, {"hooks": [FOREIGN_ENTRY], "ctx-abc": {"secret": "TOPSECRET-123"}})
    assert run_install(home, product, "--dry-run") == 0
    out = capsys.readouterr().out
    assert "necro-guard" in out
    assert "TOPSECRET-123" not in out
    assert "ctx-abc" not in out


def test_missing_python_interpreter_aborts(
    home: Path, product: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Covers install R3."""
    missing = tmp_path / "no-such-python.exe"
    assert run_install(home, product, "--python", str(missing)) == 1
    assert "python interpreter not found" in capsys.readouterr().err
    assert not home.exists()


def test_a_hook_dropped_from_the_source_is_uninstalled(home: Path, product: Path) -> None:
    """Covers install R1, R2."""
    stale = {
        "id": "necro-gone",
        "name": "Necromancer: removed hook",
        "event": "PreToolUse",
        "command": "python gone.py",
        "enabled": True,
    }
    path = write_hooks(home, {"hooks": [FOREIGN_ENTRY, stale]})
    assert run_install(home, product) == 0
    ids = [h["id"] for h in load(path)["hooks"]]
    assert "necro-gone" not in ids  # ours, no longer in crew/hooks.json
    assert FOREIGN_ENTRY["id"] in ids  # not ours, kept
    assert "necro-guard" in ids
