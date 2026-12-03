"""Install the Notebook Necromancer hooks and skills into a Kiro Crew data home.

What it does (everything is idempotent):
  * copies crew/hooks/necro_*.py to <home>/necromancer/hooks/ and writes config.json there;
  * merges crew/hooks.json into <home>/hooks.json, touching only entries whose id it owns
    (`necro-*`); other entries and every other top-level key are kept as they are;
  * copies skills/<name>/ (folders with a SKILL.md) to <home>/skills/<name>/.

The gateway reads hooks.json once at start, so restart Kiro Crew after installing.

Usage:
  python scripts/install_crew.py [--dry-run] [--home PATH] [--product-repo PATH]
                                 [--python PATH] [--uv PATH]
"""

from __future__ import annotations

import argparse
import contextlib
import difflib
import errno
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
HOOKS_SOURCE = REPO_ROOT / "crew" / "hooks.json"
HOOK_SCRIPTS_DIR = REPO_ROOT / "crew" / "hooks"
SKILLS_SOURCE = REPO_ROOT / "skills"
OWNED_ID_PREFIX = "necro-"
PM_SUBAGENTS = (
    "necro-architect",
    "necro-builder",
    "necro-reviewer",
    "necro-tester",
    "necro-scout",
    "necro-designer",
)
INSTALL_SUBDIR = Path("necromancer") / "hooks"
BACKUP_SUFFIX = ".necro-backup"
SKILL_MARKER = ".necromancer-crew"
LOCK_TIMEOUT_SECONDS = 30.0
SELFTEST_TIMEOUT_SECONDS = 60
MANAGED_FIELDS = ("name", "event", "matcher", "matcher_mode", "command", "timeout")
ENTRY_DEFAULTS: dict[str, Any] = {
    "skills": [],
    "enabled": True,
    "last_run": 0.0,
    "last_status": "",
    "last_error": "",
    "run_count": 0,
}
RESTART_NOTICE = (
    "Restart Kiro Crew to load the hooks: the gateway reads hooks.json once at start, and "
    "a Hooks-tab edit made before the restart can overwrite this file."
)


class InstallError(Exception):
    """A problem the user can fix; printed without a traceback."""


# --------------------------------------------------------------------------- commands


def render_command(python: str, script: Path) -> str:
    """Command line for `%ComSpec% /c "<command>"` (Windows) or `/bin/sh -c` (elsewhere)."""
    for text in (python, str(script)):
        if "\n" in text or '"' in text:
            raise InstallError(f"path contains a newline or a double quote: {text!r}")
        if os.name == "nt" and "%" in text:
            raise InstallError(f"path contains '%', which cmd.exe would expand: {text!r}")
    if os.name == "nt":
        return f'"{python}" "{script}"'
    return shlex.join([python, str(script)])


def run_command_line(command: str, payload: str) -> subprocess.CompletedProcess[str]:
    """Run a rendered command the way Crew does (cmd /c on Windows, /bin/sh -c elsewhere)."""
    # shell=True is deliberate and the only faithful way to reproduce Crew's spawn
    # (`%ComSpec% /c "<command>"`, asyncio.create_subprocess_shell): an argument list would go
    # through list2cmdline, which backslash-escapes the quotes around the interpreter and script
    # paths, and cmd.exe does not read those escapes. The command is rendered by this script from
    # absolute paths and rejects `"`, `%` and newlines, so no outside text reaches the shell.
    return subprocess.run(
        command,
        input=payload,
        shell=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=SELFTEST_TIMEOUT_SECONDS,
        check=False,
    )


def selftest_cases(hook_id: str) -> list[tuple[str, int]]:
    """(stdin payload, expected exit code) pairs that need no product repo state."""
    if hook_id == "necro-guard":
        allow = {"hook_event_name": "PreToolUse", "tool_name": "Reading README.md"}
        block = {
            "hook_event_name": "PreToolUse",
            "tool_name": "Running: git push --force",
            "tool_input": {"command": "git push --force origin main"},
            "agent_role": "necro-builder",
        }
        return [(json.dumps(allow), 0), (json.dumps(block), 2), ("not json", 2)]
    if hook_id == "necro-lint":
        quiet = {"hook_event_name": "PostToolUse", "tool_name": "Reading README.md"}
        return [(json.dumps(quiet), 0), ("not json", 1)]
    if hook_id == "necro-stop":
        other = {"hook_event_name": "Stop", "agent_role": "someone-else"}
        return [(json.dumps(other), 0), ("not json", 1)]
    if hook_id == "necro-push-gate":
        quiet = {"hook_event_name": "PreToolUse", "tool_name": "Reading README.md"}
        branch = {
            "hook_event_name": "PreToolUse",
            "tool_name": "git push origin feature:feature",
            "tool_input": {"command": "git push origin feature:feature"},
        }
        sub_agent = {
            "hook_event_name": "PreToolUse",
            "tool_name": "git push origin main",
            "tool_input": {"command": "git push origin main", "cwd": str(REPO_ROOT)},
            "subagent_id": "selftest",
        }
        return [
            (json.dumps(quiet), 0),
            (json.dumps(branch), 0),
            (json.dumps(sub_agent), 2),
            ("not json", 2),
        ]
    return []


def selftest(commands: dict[str, str]) -> None:
    """Run each hook command with sample payloads; raise InstallError on any mismatch."""
    for hook_id, command in commands.items():
        for payload, expected in selftest_cases(hook_id):
            result = run_command_line(command, payload)
            if result.returncode != expected:
                raise InstallError(
                    f"self-test failed for {hook_id}: expected exit {expected}, got "
                    f"{result.returncode} for payload {payload[:60]!r}.\n"
                    f"command: {command}\nstderr: {result.stderr.strip()[-400:]}"
                )


# --------------------------------------------------------------------------- hook files


def hook_script_files() -> list[Path]:
    files = sorted(HOOK_SCRIPTS_DIR.glob("necro_*.py"))
    if not files:
        raise InstallError(f"no hook scripts found in {HOOK_SCRIPTS_DIR}")
    return files


def load_source_hooks() -> list[dict[str, Any]]:
    try:
        data = json.loads(HOOKS_SOURCE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise InstallError(f"cannot read {HOOKS_SOURCE}: {exc}") from exc
    hooks = data.get("hooks") if isinstance(data, dict) else None
    if not isinstance(hooks, list) or not hooks:
        raise InstallError(f"{HOOKS_SOURCE} has no hooks list")
    for hook in hooks:
        if not isinstance(hook, dict) or not str(hook.get("id", "")).startswith(OWNED_ID_PREFIX):
            raise InstallError(f"source hook ids must start with {OWNED_ID_PREFIX!r}: {hook!r}")
        if not isinstance(hook.get("script"), str):
            raise InstallError(f"source hook {hook['id']} has no 'script'")
    return hooks


def render_entries(
    source: list[dict[str, Any]], python: str, script_dir: Path
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for hook in source:
        script = script_dir / hook["script"]
        entry = {key: value for key, value in hook.items() if key != "script"}
        entry["command"] = render_command(python, script)
        entries.append(entry)
    return entries


WORKTREE_DIR_NAME = ".kirocrew-work"


def worktree_root_for(product_repo: Path) -> Path:
    """Where the Crew Task Runner puts its git worktrees: <product repo parent>/.kirocrew-work.

    Source: kiro_crew/git_coord.py `init_workspace` sets
    `wt_dir = Path(repo_root).parent / ".kirocrew-work" / run.task_id`.
    """
    return product_repo.parent / WORKTREE_DIR_NAME


def config_text(product_repo: Path, python: str, uv: str, state_dir: Path) -> str:
    config = {
        "product_repo": str(product_repo),
        "python": python,
        "uv": uv,
        "state_dir": str(state_dir),
        "worktree_root": str(worktree_root_for(product_repo)),
        "pm_subagents": list(PM_SUBAGENTS),
        # Repos whose `main` the main chat session may push (necro-push-gate).
        "push_repos": [str(product_repo), str(REPO_ROOT)],
    }
    return json.dumps(config, indent=2) + "\n"


def copy_hook_files(target: Path, config: str) -> None:
    target.mkdir(parents=True, exist_ok=True)
    for path in hook_script_files():
        atomic_write_bytes(target / path.name, path.read_bytes())
    atomic_write_bytes(target / "config.json", config.encode("utf-8"))


# --------------------------------------------------------------------------- hooks.json merge


def merge_hooks(existing: dict[str, Any], rendered: list[dict[str, Any]]) -> dict[str, Any]:
    """New hooks.json content: our entries added or refreshed, everything else untouched."""
    merged = dict(existing)  # keeps every foreign top-level key, in order
    current = existing.get("hooks", [])
    if not isinstance(current, list):
        raise InstallError("hooks.json has a 'hooks' value that is not a list; refusing to edit")
    entries = list(current)
    positions = {
        entry["id"]: index
        for index, entry in enumerate(entries)
        if isinstance(entry, dict) and isinstance(entry.get("id"), str)
    }
    for fresh in rendered:
        index = positions.get(fresh["id"])
        if index is None:
            entry = {"id": fresh["id"], **ENTRY_DEFAULTS, **fresh}
            entries.append(entry)
            continue
        entry = dict(entries[index])
        for key in MANAGED_FIELDS:
            if key in fresh:
                entry[key] = fresh[key]
        for key, value in ENTRY_DEFAULTS.items():
            entry.setdefault(key, value)
        entries[index] = entry  # `enabled` and run statistics stay as the user left them
    merged["hooks"] = entries
    return merged


def read_hooks_file(path: Path) -> tuple[dict[str, Any], str]:
    if not path.exists():
        return {"hooks": []}, ""
    text = path.read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise InstallError(
            f"{path} is not valid JSON ({exc}); it was left untouched. Fix or move it, then rerun."
        ) from exc
    if not isinstance(data, dict):
        raise InstallError(f"{path} is not a JSON object; it was left untouched.")
    return data, text


def dump_json(data: dict[str, Any]) -> str:
    return json.dumps(data, indent=2)


# --------------------------------------------------------------------------- lock + atomic write


@contextlib.contextmanager
def locked(path: Path) -> Iterator[None]:
    """Exclusive advisory lock on `<path>.lock`, the same file and byte Crew's writers use.

    Mirrors kiro_crew.webhooks.locked / platform_lock_compat.file_lock: the lock file is opened
    without truncating; Windows locks byte 0 with msvcrt.locking, POSIX uses flock. Gives up
    after LOCK_TIMEOUT_SECONDS instead of writing unserialized.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.parent / (path.name + ".lock")
    flags = os.O_RDWR | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(lock_path, flags | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        fd = os.open(lock_path, flags)
    try:
        deadline = time.monotonic() + LOCK_TIMEOUT_SECONDS
        while not _try_lock(fd):
            if time.monotonic() >= deadline:
                raise InstallError(
                    f"could not lock {lock_path} within {LOCK_TIMEOUT_SECONDS:.0f}s; "
                    f"another Kiro Crew process holds it. Retry in a moment."
                )
            time.sleep(0.1)
        try:
            yield
        finally:
            _unlock(fd)
    finally:
        os.close(fd)


def _try_lock(fd: int) -> bool:
    if sys.platform == "win32":
        import msvcrt

        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            if exc.errno in (errno.EACCES, getattr(errno, "EDEADLOCK", errno.EDEADLK)):
                return False
            raise
        return True
    else:
        import fcntl

        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):
                return False
            raise
        return True


def _unlock(fd: int) -> None:
    try:
        if sys.platform == "win32":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write `data` to a temp file in the same folder, flush to disk, then replace `path`."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(10):
            try:
                os.replace(temp_name, path)
                break
            except PermissionError:  # Windows: a reader holds the target for a moment
                if attempt == 9:
                    raise
                time.sleep(0.05 * (attempt + 1))
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


# --------------------------------------------------------------------------- skills


def skill_folders() -> tuple[list[Path], list[str]]:
    """(installable skill folders, messages about what was skipped)."""
    notes: list[str] = []
    if not SKILLS_SOURCE.is_dir():
        return [], [f"skills: {SKILLS_SOURCE} does not exist; nothing to install"]
    found: list[Path] = []
    for folder in sorted(p for p in SKILLS_SOURCE.iterdir() if p.is_dir()):
        if (folder / "SKILL.md").is_file():
            found.append(folder)
        else:
            notes.append(f"skills: skipped {folder.name} (no SKILL.md)")
    if not found:
        notes.append("skills: no folder with a SKILL.md found; nothing to install")
    return found, notes


def plan_skills(home: Path) -> tuple[list[tuple[Path, Path]], list[str]]:
    folders, notes = skill_folders()
    plan: list[tuple[Path, Path]] = []
    for folder in folders:
        target = home / "skills" / folder.name
        if target.exists() and not (target / SKILL_MARKER).exists():
            notes.append(
                f"skills: skipped {folder.name}: {target} exists and was not installed by this "
                f"script. Remove or rename it to let the installer manage it."
            )
            continue
        plan.append((folder, target))
        notes.append(f"skills: install {folder.name} -> {target}")
    return plan, notes


def copy_skill(source: Path, target: Path) -> None:
    for path in sorted(source.rglob("*")):
        if path.is_dir() or "__pycache__" in path.parts:
            continue
        atomic_write_bytes(target / path.relative_to(source), path.read_bytes())
    atomic_write_bytes(target / SKILL_MARKER, b"Installed by necromancer-crew install_crew.py\n")


# --------------------------------------------------------------------------- main flow


def base_python() -> str:
    """The interpreter to install into hook commands.

    Inside a virtual environment this is the base interpreter, so the hooks do not depend on a
    .venv that may be deleted: `sys._base_executable` if it exists, else `home` of pyvenv.cfg.
    """
    if sys.prefix == sys.base_prefix:
        return sys.executable
    base = getattr(sys, "_base_executable", "")
    if base and Path(base).is_file() and Path(base).resolve() != Path(sys.executable).resolve():
        return str(base)
    config = Path(sys.prefix) / "pyvenv.cfg"
    try:
        lines = config.read_text(encoding="utf-8").splitlines()
    except OSError:
        return sys.executable
    for line in lines:
        key, _, value = line.partition("=")
        if key.strip().lower() == "home" and value.strip():
            name = "python.exe" if os.name == "nt" else "python3"
            candidate = Path(value.strip()) / name
            if candidate.is_file():
                return str(candidate)
    return sys.executable


def resolve_python(value: str | None) -> str:
    return str(Path(value or base_python()).absolute())


def install(
    home: Path, product_repo: Path, python: str, uv: str, dry_run: bool, out: Any = print
) -> int:
    if not product_repo.is_dir():
        raise InstallError(f"product repo not found: {product_repo} (use --product-repo)")
    if not Path(python).is_file():
        raise InstallError(f"python interpreter not found: {python} (use --python)")
    source = load_source_hooks()
    script_dir = (home / INSTALL_SUBDIR).absolute()
    hooks_path = home / "hooks.json"
    config = config_text(product_repo.absolute(), python, uv, script_dir)

    with tempfile.TemporaryDirectory(prefix="necro-selftest-") as staging_name:
        staging = Path(staging_name)
        copy_hook_files(staging, config_text(product_repo.absolute(), python, uv, staging))
        selftest({e["id"]: e["command"] for e in render_entries(source, python, staging)})
    out("self-test: all hook commands passed")

    rendered = render_entries(source, python, script_dir)
    existing, old_text = read_hooks_file(hooks_path)
    merged = merge_hooks(existing, rendered)
    new_text = dump_json(merged)
    changed = dump_json(existing) != new_text
    skill_plan, skill_notes = plan_skills(home)

    if dry_run:
        # Only the `hooks` list is diffed: foreign top-level keys (webhook contexts) are never
        # printed, not even as context lines.
        diff = difflib.unified_diff(
            json.dumps(existing.get("hooks", []), indent=2).splitlines(),
            json.dumps(merged.get("hooks", []), indent=2).splitlines(),
            n=0,
            fromfile=f"{hooks_path} [hooks]",
            tofile=f"{hooks_path} [hooks] (after install)",
            lineterm="",
        )
        out("\n".join(diff) if changed else f"{hooks_path}: already up to date")
        out(
            f"hook files: would copy {len(hook_script_files())} scripts + config.json "
            f"to {script_dir}"
        )
        for note in skill_notes:
            out(note.replace("install ", "would install ", 1) if "install " in note else note)
        out("dry run: nothing was written")
        return 0

    copy_hook_files(script_dir, config)
    selftest({e["id"]: e["command"] for e in rendered})
    with locked(hooks_path):
        existing, old_text = read_hooks_file(hooks_path)  # re-read under the lock
        merged = merge_hooks(existing, rendered)
        new_text = dump_json(merged)
        if dump_json(existing) == new_text:
            out(f"{hooks_path}: already up to date")
        else:
            backup = hooks_path.with_name(hooks_path.name + BACKUP_SUFFIX)
            if hooks_path.exists() and not backup.exists():
                atomic_write_bytes(backup, old_text.encode("utf-8"))
                out(f"backup: {backup}")
            atomic_write_bytes(hooks_path, new_text.encode("utf-8"))
            out(
                f"{hooks_path}: wrote {len(rendered)} hooks "
                f"({', '.join(str(e['id']) for e in rendered)})"
            )
    for source_dir, target in skill_plan:
        copy_skill(source_dir, target)
    for note in skill_notes:
        out(note)
    out(RESTART_NOTICE)
    return 0


def default_home() -> Path:
    return Path.home() / ".kiro" / "crew"


def default_product_repo() -> Path:
    return REPO_ROOT.parent / "notebook-necromancer"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else None)
    parser.add_argument("--dry-run", action="store_true", help="print the diff, write nothing")
    parser.add_argument("--home", type=Path, default=default_home(), help="Crew data home")
    parser.add_argument("--product-repo", type=Path, default=default_product_repo())
    parser.add_argument("--python", default=None, help="interpreter for hook commands")
    parser.add_argument("--uv", default=None, help="uv executable (default: found on PATH)")
    args = parser.parse_args(argv)
    uv = args.uv if args.uv is not None else (shutil.which("uv") or "")
    try:
        return install(
            args.home.absolute(),
            args.product_repo.absolute(),
            resolve_python(args.python),
            uv,
            args.dry_run,
        )
    except InstallError as exc:
        print(f"install_crew: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
