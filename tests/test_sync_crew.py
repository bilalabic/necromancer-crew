"""Tests for scripts/sync_crew.py (no network; targets live under tmp_path)."""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
REAL_PRODUCT = ROOT.parent / "notebook-necromancer"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("sync_crew", ROOT / "scripts" / "sync_crew.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["sync_crew"] = module
    spec.loader.exec_module(module)
    return module


sync = _load()


@pytest.fixture
def product(tmp_path: Path) -> Path:
    root = tmp_path / "product"
    agents = root / ".kiro" / "agents"
    (agents / "prompts").mkdir(parents=True)
    (agents / "prompts" / "alpha.md").write_text("alpha prompt\n", encoding="utf-8")
    (agents / "prompts" / "beta.md").write_text("beta prompt\n", encoding="utf-8")
    alpha = {
        "name": "alpha",
        "description": "First agent.",
        "model": "claude-sonnet-5.5",
        "prompt": "file://./prompts/alpha.md",
        "tools": ["read", "subagent/beta"],
        "includeMcpJson": False,
        "permissions": {
            "rules": [
                {"capability": "fs_write", "match": ["src/**"], "effect": "allow"},
                {"capability": "fs_read", "match": ["**/.env"], "exclude": ["x"], "effect": "deny"},
            ]
        },
        "resources": ["file://.kiro/steering/*.md"],
    }
    beta = {
        "name": "beta",
        "description": "Second agent.",
        "model": "claude-haiku-5.5",
        "prompt": "file://./prompts/beta.md",
        "tools": ["read"],
    }
    (agents / "alpha.json").write_text(json.dumps(alpha), encoding="utf-8")
    (agents / "beta.json").write_text(json.dumps(beta), encoding="utf-8")
    return root


def run(product: Path, target: Path, *extra: str) -> int:
    argv = [
        "--product-repo",
        str(product),
        "--target",
        str(target),
        "--overlays",
        str(product / "none.json"),
        "--no-validate",
        *extra,
    ]
    return int(sync.main(argv))


def test_conversion(product: Path, tmp_path: Path) -> None:
    """Covers sync R1."""
    target = tmp_path / "out"
    assert run(product, target) == 0
    alpha = json.loads((target / "alpha.json").read_text(encoding="utf-8"))
    assert alpha["model"] == "claude-sonnet-5.5"
    assert alpha["description"] == "First agent." + sync.OWNER_MARKER
    prompt = (product / ".kiro" / "agents" / "prompts" / "alpha.md").resolve().as_uri()
    assert alpha["prompt"] == prompt
    assert alpha["resources"] == [product.resolve().as_uri() + "/.kiro/steering/*.md"]
    assert alpha["permissions"]["rules"][1]["exclude"] == ["x"]
    assert "allowedTools" not in alpha
    assert "toolsSettings" not in alpha
    text = (target / "alpha.json").read_bytes()
    assert text.endswith(b"}\n")
    assert b"\r" not in text
    assert not text.startswith(b"\xef\xbb\xbf")


def test_missing_model_fails(product: Path, tmp_path: Path) -> None:
    """Covers sync R1."""
    path = product / ".kiro" / "agents" / "beta.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    del data["model"]
    path.write_text(json.dumps(data), encoding="utf-8")
    assert run(product, tmp_path / "out") == 2
    assert not (tmp_path / "out").exists()


def test_idempotent_and_mtime_kept(
    product: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Covers sync R2."""
    target = tmp_path / "out"
    run(product, target)
    first = capsys.readouterr().out
    assert "alpha: created" in first
    before = {p.name: p.stat().st_mtime_ns for p in target.glob("*.json")}
    assert run(product, target) == 0
    second = capsys.readouterr().out
    assert "alpha: unchanged" in second
    assert "beta: unchanged" in second
    after = {p.name: p.stat().st_mtime_ns for p in target.glob("*.json")}
    assert before == after


def test_dry_run_prints_diff_and_writes_nothing(
    product: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Covers sync R3."""
    target = tmp_path / "out"
    assert run(product, target, "--dry-run") == 0
    out = capsys.readouterr().out
    assert "--- /dev/null" in out
    assert "+++ b/alpha.json" in out
    assert not target.exists()


def test_check_exit_codes(product: Path, tmp_path: Path) -> None:
    """Covers sync R4."""
    target = tmp_path / "out"
    assert run(product, target, "--check") == 1
    assert not target.exists()
    assert run(product, target) == 0
    assert run(product, target, "--check") == 0
    (target / "beta.json").write_text(
        (target / "beta.json").read_text(encoding="utf-8").replace("Second", "Other"),
        encoding="utf-8",
    )
    assert run(product, target, "--check") == 1


def test_foreign_file_refused(product: Path, tmp_path: Path) -> None:
    """Covers sync R5."""
    target = tmp_path / "out"
    target.mkdir()
    foreign = target / "alpha.json"
    foreign.write_text('{"name": "alpha", "description": "mine"}\n', encoding="utf-8")
    assert run(product, target) == 2
    assert foreign.read_text(encoding="utf-8") == '{"name": "alpha", "description": "mine"}\n'
    assert run(product, target, "--force") == 0
    assert sync.OWNER_MARKER in foreign.read_text(encoding="utf-8")


def test_overlay_merge(product: Path, tmp_path: Path) -> None:
    """Covers sync R6."""
    overlays = tmp_path / "overlays.json"
    overlays.write_text(
        json.dumps({"alpha": {"tools": ["read", "@kirocrew-core/send_message"]}}),
        encoding="utf-8",
    )
    target = tmp_path / "out"
    argv = ["--product-repo", str(product), "--target", str(target)]
    assert sync.main([*argv, "--overlays", str(overlays), "--no-validate"]) == 0
    alpha = json.loads((target / "alpha.json").read_text(encoding="utf-8"))
    assert alpha["tools"] == ["read", "subagent/beta", "@kirocrew-core/send_message"]
    overlays.write_text(json.dumps({"ghost": {"tools": ["x"]}}), encoding="utf-8")
    assert sync.main([*argv, "--overlays", str(overlays), "--no-validate"]) == 2


def test_not_carried_listing(
    product: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Covers sync R7."""
    run(product, tmp_path / "out")
    out = capsys.readouterr().out
    assert "Not carried" in out
    assert "alpha: fs_write allow x1 [src/**]" in out
    assert "alpha: tools subagent/beta" in out
    assert "alpha: 3 relative fs glob(s)" in out
    assert "reasoning effort" in out


@pytest.mark.skipif(not REAL_PRODUCT.is_dir(), reason="product repo not checked out")
def test_real_product_agents(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Covers sync R1, R2, R6."""
    target = tmp_path / "out"
    argv = ["--product-repo", str(REAL_PRODUCT), "--target", str(target)]
    assert sync.main([*argv, "--no-validate"]) == 0
    names = sorted(p.stem for p in target.glob("*.json"))
    assert len(names) == 7
    assert "necro-pm" in names
    pm = json.loads((target / "necro-pm.json").read_text(encoding="utf-8"))
    assert "@kirocrew-core/send_message" in pm["tools"]
    assert pm["prompt"].startswith("file:///")
    assert sync.main([*argv, "--no-validate", "--check"]) == 0
    capsys.readouterr()


@pytest.mark.skipif(shutil.which("kirocrew") is None, reason="kirocrew not installed")
@pytest.mark.skipif(not REAL_PRODUCT.is_dir(), reason="product repo not checked out")
def test_real_validation(tmp_path: Path) -> None:
    """Covers sync R8."""
    argv = ["--product-repo", str(REAL_PRODUCT), "--target", str(tmp_path / "out")]
    assert sync.main(argv) == 0


def test_failed_validation_writes_nothing(
    product: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Covers sync R8."""

    def fail(items: list[object]) -> None:
        raise sync.SyncError("kirocrew agent validate failed: synthetic problem")

    monkeypatch.setattr(sync, "validate", fail)
    target = tmp_path / "out"
    argv = ["--product-repo", str(product), "--target", str(target)]
    assert sync.main([*argv, "--overlays", str(product / "none.json")]) == 2
    assert not target.exists()


def test_prompt_without_dot_prefix(product: Path, tmp_path: Path) -> None:
    """Covers sync R1."""
    path = product / ".kiro" / "agents" / "beta.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["prompt"] = "file://prompts/beta.md"
    path.write_text(json.dumps(data), encoding="utf-8")
    target = tmp_path / "out"
    assert run(product, target) == 0
    beta = json.loads((target / "beta.json").read_text(encoding="utf-8"))
    expected = (product / ".kiro" / "agents" / "prompts" / "beta.md").resolve().as_uri()
    assert beta["prompt"] == expected


REPO_A = "C:\\work\\repo"


def test_git_dir_variants() -> None:
    """Covers sync R9."""
    patterns = ["git diff", "git diff *", "git *--output*", "git -C x log", "uv *", "git diff *"]
    assert sync.git_dir_variants(patterns, [REPO_A, "C:/work/repo"]) == [
        "git diff",
        "git -C C:\\work\\repo diff",
        "git -C C:/work/repo diff",
        "git diff *",
        "git -C C:\\work\\repo diff *",
        "git -C C:/work/repo diff *",
        "git *--output*",
        "git -C x log",
        "uv *",
        "git diff *",
    ]


def test_git_dir_spellings_skip_unsafe_paths(tmp_path: Path) -> None:
    """Covers sync R9."""
    plain = tmp_path / "plain"
    spaced = tmp_path / "with space"
    starred = tmp_path / "glob[1]"
    for folder in (plain, spaced, starred):
        folder.mkdir()
    spellings = sync.git_dir_spellings([plain, spaced, starred])
    assert spellings[0] == str(plain.resolve())
    assert all("space" not in s and "glob" not in s for s in spellings)


def test_git_dir_variants_in_shell_rules_only(product: Path, tmp_path: Path) -> None:
    """Covers sync R9."""
    path = product / ".kiro" / "agents" / "beta.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["permissions"] = {
        "rules": [
            {"capability": "shell", "match": ["git status"], "effect": "allow"},
            {"capability": "shell", "match": ["*"], "exclude": ["git status"], "effect": "deny"},
            {"capability": "fs_write", "match": ["git status"], "effect": "deny"},
        ]
    }
    path.write_text(json.dumps(data), encoding="utf-8")
    target = tmp_path / "out"
    assert run(product, target, "--git-repo", str(product)) == 0
    rules = json.loads((target / "beta.json").read_text(encoding="utf-8"))["permissions"]["rules"]
    repo = str(product.resolve())
    expected = [
        "git status",
        f"git -C {repo} status",
        f"git -C {repo.replace(chr(92), '/')} status",
    ]
    expected = list(dict.fromkeys(expected))
    assert rules[0]["match"] == expected
    assert rules[1]["match"] == ["*"]
    assert rules[1]["exclude"] == expected
    assert rules[2]["match"] == ["git status"]


def _allowed(command: str, rules: list[dict[str, Any]]) -> bool:
    """Worst-case reading of the shell rules: `*` matches anything, spaces included."""
    from fnmatch import fnmatchcase

    def hits(patterns: list[str]) -> bool:
        return any(fnmatchcase(command, p) for p in patterns)

    shell = [r for r in rules if r.get("capability") == "shell"]
    for rule in shell:
        if rule["effect"] == "deny" and hits(rule["match"]) and not hits(rule.get("exclude", [])):
            return False
    return any(r["effect"] == "allow" and hits(r["match"]) for r in shell)


@pytest.mark.skipif(not REAL_PRODUCT.is_dir(), reason="product repo not checked out")
def test_real_reviewer_git_dir_reads_and_nothing_else(tmp_path: Path) -> None:
    """Covers sync R1, R9."""
    target = tmp_path / "out"
    argv = ["--product-repo", str(REAL_PRODUCT), "--target", str(target), "--no-validate"]
    assert sync.main(argv) == 0
    rules = json.loads((target / "necro-reviewer.json").read_text(encoding="utf-8"))["permissions"][
        "rules"
    ]
    for repo in (str(REAL_PRODUCT.resolve()), str(ROOT.resolve())):
        for spelling in (repo, repo.replace("\\", "/")):
            for read in ("status", "diff --stat", "log --oneline -2", "show HEAD"):
                assert _allowed(f"git -C {spelling} {read}", rules), (spelling, read)
            for write in (
                "commit -am log --allow-empty",
                "branch -D main log",
                "tag x show",
                "-c core.pager=more log -1",
                "push origin HEAD:refs/heads/x",
                "diff --output=x",
            ):
                assert not _allowed(f"git -C {spelling} {write}", rules), (spelling, write)
    assert not _allowed("git -C C:\\other\\repo status", rules)
    assert not _allowed("git -C . commit -am log", rules)
    added = [r for r in rules if r.get("match") == ["git *-c *"]]
    assert not added  # a spec-level deny on inline config is auto-approved anyway (sync R9)
