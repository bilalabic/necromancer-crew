"""Shared helpers for the Notebook Necromancer Kiro Crew hooks (standard library only).

Crew runs a hook as `cmd /c "<command>"` with the event JSON on stdin and a reduced
environment, so nothing here depends on environment variables. Settings come from a
`config.json` that sits next to the installed scripts (or from `--config` in tests).

Payload shapes are only partly documented. Crew's own shape carries `tool_name` (the call's
title, for example `Editing C:\\x\\a.py`) and a raw `tool_input` dict that may be missing.
kiro-cli's shape carries the real tool name (`execute_bash`, `fs_write`) and `tool_input`.
Everything here therefore reads strings out of whatever is present and never assumes a field.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import traceback
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TextIO

CONFIG_NAME = "config.json"
STATE_NAME = "state.json"
PATH_KEY_PARTS = (
    "path",
    "file",
    "dir",
    "target",
    "dest",
    "source",
    "src",
    "uri",
    "folder",
    "include",
    "glob",
)
COMMAND_KEY_PARTS = ("command", "cmd", "script")
CWD_KEYS = ("cwd", "workdir", "working_dir", "working_directory", "workingdir")
CONTENT_KEYS = frozenset(
    {
        "content",
        "contents",
        "file_text",
        "filetext",
        "text",
        "new_str",
        "new_string",
        "newstring",
        "newstr",
        "old_str",
        "old_string",
        "replacement",
        "insert_text",
        "patch",
        "diff",
        "edits",
        "append",
        "body",
    }
)
_MAX_DEPTH = 6


@dataclass(frozen=True)
class Config:
    """Installed settings: where the product repo is and which tools to run."""

    product_repo: Path
    python: str
    uv: str = ""
    state_dir: Path | None = None
    worktree_root: Path | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def worktree_dirs(self) -> list[Path]:
        """Task Runner worktrees: every directory directly under `worktree_root`."""
        root = self.worktree_root
        if root is None or not root.is_dir():
            return []
        try:
            return sorted(p for p in root.iterdir() if p.is_dir())
        except OSError:
            return []

    def roots(self) -> list[Path]:
        """The product repo followed by its worktrees."""
        return [self.product_repo, *self.worktree_dirs()]

    def root_of(self, path: str | Path) -> Path | None:
        """The product repo or worktree that contains `path`, if any."""
        for root in self.roots():
            if is_inside(path, root):
                return root
        return None

    @property
    def state_path(self) -> Path:
        return (self.state_dir or Path(__file__).resolve().parent) / STATE_NAME


def default_config_path() -> Path:
    return Path(__file__).resolve().parent / CONFIG_NAME


def load_config(path: Path | None = None) -> Config:
    """Read the installed config; raises a clear error when it is missing or broken."""
    target = path or default_config_path()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise RuntimeError(f"config file not found: {target}") from None
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"config file unreadable ({target}): {exc}") from None
    if not isinstance(raw, dict) or not isinstance(raw.get("product_repo"), str):
        raise RuntimeError(f"config file {target} has no 'product_repo' string")
    state_dir = raw.get("state_dir")
    worktree_root = raw.get("worktree_root")
    return Config(
        product_repo=Path(raw["product_repo"]),
        python=str(raw.get("python") or sys.executable),
        uv=str(raw.get("uv") or ""),
        state_dir=Path(state_dir) if isinstance(state_dir, str) and state_dir else target.parent,
        worktree_root=Path(worktree_root)
        if isinstance(worktree_root, str) and worktree_root
        else None,
        extra=raw,
    )


def parse_args(argv: Sequence[str]) -> Path | None:
    """The value of `--config <path>` if present."""
    args = list(argv)
    for index, arg in enumerate(args):
        if arg == "--config" and index + 1 < len(args):
            return Path(args[index + 1])
        if arg.startswith("--config="):
            return Path(arg.split("=", 1)[1])
    return None


class PayloadError(Exception):
    """The stdin payload is empty or not a JSON object."""


def parse_payload(text: str) -> dict[str, Any]:
    if not text.strip():
        raise PayloadError("stdin was empty (expected the hook event JSON)")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise PayloadError(f"stdin is not valid JSON ({exc.msg} at char {exc.pos})") from None
    if not isinstance(data, dict):
        raise PayloadError("stdin JSON is not an object")
    return data


def tool_input_of(payload: dict[str, Any]) -> dict[str, Any]:
    value = payload.get("tool_input")
    return value if isinstance(value, dict) else {}


def agent_role_of(payload: dict[str, Any]) -> str:
    value = payload.get("agent_role")
    return value.strip().lower() if isinstance(value, str) else ""


def _key_has(key: str, parts: Sequence[str]) -> bool:
    """True when a word of `key` is, starts with, or ends with one of `parts`.

    A plain substring test matched keys that only happen to contain the letters: `description`
    holds `script` (de-script-ion) and `security` holds `uri`, so a tool call's own description
    was read as a command and denied for the words inside it. Matching on word boundaries keeps
    `command`, `commands`, `shell_command`, `cmd` and `scriptText`, and drops `description`.
    """
    for word in re.split(r"[^a-z0-9]+", key.lower()):
        if not word:
            continue
        if any(word == part or word.startswith(part) or word.endswith(part) for part in parts):
            return True
    return False


def walk_strings(value: Any, depth: int = 0) -> Iterator[tuple[str, str]]:
    """(key, string) for every string under `value`; list items inherit the parent key."""
    if depth > _MAX_DEPTH:
        return
    if isinstance(value, dict):
        for key, item in value.items():
            name = str(key)
            if isinstance(item, str):
                yield name, item
            else:
                for sub_key, text in walk_strings(item, depth + 1):
                    yield sub_key or name, text
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, str):
                yield "", item
            else:
                yield from walk_strings(item, depth + 1)


def input_paths(tool_input: dict[str, Any]) -> list[str]:
    """String values under path-like keys (path, file_path, target, destination, uri, ...)."""
    found: list[str] = []
    for key, text in _all_pairs(tool_input):
        if (
            text
            and key.lower() not in CONTENT_KEYS
            and _key_has(key, PATH_KEY_PARTS)
            and "\n" not in text
            and len(text) < 1000
        ):
            found.append(text)
    return found


def input_commands(tool_input: dict[str, Any]) -> list[str]:
    """String values under command-like keys (command, cmd, script, ...)."""
    return [
        text
        for key, text in _all_pairs(tool_input)
        if text and key.lower() not in CONTENT_KEYS and _key_has(key, COMMAND_KEY_PARTS)
    ]


def _all_pairs(tool_input: dict[str, Any]) -> Iterator[tuple[str, str]]:
    """Pairs with the nearest named key, so `operations: [{path: ..}]` yields ('path', ..)."""
    yield from _pairs(tool_input, 0)


def _pairs(value: Any, depth: int) -> Iterator[tuple[str, str]]:
    if depth > _MAX_DEPTH:
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, str):
                yield str(key), item
            elif isinstance(item, list):
                for element in item:
                    if isinstance(element, str):
                        yield str(key), element
                    else:
                        yield from _pairs(element, depth + 1)
            else:
                yield from _pairs(item, depth + 1)
    elif isinstance(value, list):
        for element in value:
            yield from _pairs(element, depth + 1)


def input_cwd(tool_input: dict[str, Any]) -> str:
    for key, text in _all_pairs(tool_input):
        if key.lower() in CWD_KEYS and text:
            return text
    return ""


def has_content_key(tool_input: dict[str, Any]) -> bool:
    return any(key.lower() in CONTENT_KEYS for key, _ in _all_pairs_any(tool_input))


def _all_pairs_any(value: Any, depth: int = 0) -> Iterator[tuple[str, Any]]:
    """Every (key, value) pair at any depth, whatever the value type."""
    if depth > _MAX_DEPTH:
        return
    if isinstance(value, dict):
        for key, item in value.items():
            yield str(key), item
            yield from _all_pairs_any(item, depth + 1)
    elif isinstance(value, list):
        for element in value:
            yield from _all_pairs_any(element, depth + 1)


def path_key(path: str | Path) -> str:
    """Normalised comparison key: absolute, forward slashes, case-folded on Windows."""
    # realpath resolves 8.3 short names, `\\?\` prefixes, symlinks and junctions on both sides.
    raw = os.fspath(path)
    if raw.startswith("\\\\?\\UNC\\"):
        raw = "\\\\" + raw[8:]
    elif raw.startswith(("\\\\?\\", "\\\\.\\")):
        raw = raw[4:]
    text = os.path.normcase(os.path.realpath(os.path.abspath(raw)))
    if text.startswith("\\\\?\\"):
        text = text[4:]
    return text.replace("\\", "/").rstrip("/")


def is_inside(path: str | Path, root: str | Path) -> bool:
    child, parent = path_key(path), path_key(root)
    return child == parent or child.startswith(parent + "/")


def clean_path_text(text: str) -> str:
    """Strip quotes and a file:// prefix from a path-looking string."""
    value = text.strip().strip("\"'")
    if value.lower().startswith("file://"):
        value = value[7:]
        if re.match(r"^/[A-Za-z]:", value):
            value = value[1:]
    return value


def resolve_candidate(text: str, bases: Sequence[str | Path]) -> list[Path]:
    """Absolute interpretations of `text`: itself if absolute, else once per base directory."""
    value = clean_path_text(text)
    if not value or "\n" in value:
        return []
    value = os.path.expanduser(value) if value.startswith("~") else value
    candidate = Path(value)
    if candidate.is_absolute() or re.match(r"^[A-Za-z]:[\\/]", value):
        return [Path(os.path.abspath(value))]
    return [Path(os.path.abspath(os.path.join(os.fspath(base), value))) for base in bases]


def stable_hash(parts: Sequence[bytes]) -> str:
    import hashlib

    digest = hashlib.sha256()
    for part in parts:
        digest.update(len(part).to_bytes(8, "big"))
        digest.update(part)
    return digest.hexdigest()


def read_state(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def write_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    temp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    os.replace(temp, path)


@dataclass
class HookIO:
    """Streams a hook reads and writes; tests swap them for in-memory buffers."""

    stdin_text: str
    stdout: TextIO
    stderr: TextIO


def real_io() -> HookIO:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    return HookIO(sys.stdin.read() if not sys.stdin.isatty() else "", sys.stdout, sys.stderr)


FAILURE_HINT = (
    "Disable this hook on the Kiro Crew Hooks tab, or rerun `python scripts/install_crew.py` "
    "from the necromancer-crew repo to reinstall it."
)


def run_hook(
    name: str,
    body: Callable[[dict[str, Any], HookIO], int],
    io: HookIO,
    *,
    fail_code: int,
) -> int:
    """Run `body` with fail-closed handling.

    A payload that is not JSON, or any unexpected exception, ends in `fail_code` (2 for the
    PreToolUse guard, 1 elsewhere) with a one-line stderr message naming the hook, the problem
    and the fix. No state is kept between calls, so only the call being checked is affected.
    """
    try:
        payload = parse_payload(io.stdin_text)
    except PayloadError as exc:
        print(f"{name}: {exc}. {FAILURE_HINT}", file=io.stderr)
        return fail_code
    try:
        return body(payload, io)
    except Exception as exc:
        detail = f"{type(exc).__name__}: {exc}".replace("\n", " ")
        location = _last_frame(exc)
        print(
            f"{name}: internal error ({detail}{location}). "
            f"This call was not checked. {FAILURE_HINT}",
            file=io.stderr,
        )
        return fail_code


def _last_frame(exc: BaseException) -> str:
    frames = traceback.extract_tb(exc.__traceback__)
    if not frames:
        return ""
    last = frames[-1]
    return f" at {Path(last.filename).name}:{last.lineno}"


SKIP_PARTS = frozenset({".git", ".venv", "node_modules", ".next", "__pycache__", ".mypy_cache"})


def tail(text: str, lines: int = 25) -> str:
    return "\n".join(text.strip().splitlines()[-lines:])


def run_product_script(
    cfg: Config, script: str, args: Sequence[str], timeout: float, root: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """Run `scripts/<script>` of `root` (default: the product repo) with the configured python.

    With a worktree as `root`, the worktree's own script is used and cwd is the worktree; the
    product repo's script is the fallback when the worktree has none.

    The hook environment has no custom variables, so the interpreter and the uv folder come
    from the config. stdin is closed so the product script falls back to its own file lists.
    Raises RuntimeError with a fix when the repo, script or interpreter is missing.
    """
    base = root or cfg.product_repo
    script_path = base / "scripts" / script
    if not script_path.is_file():
        script_path = cfg.product_repo / "scripts" / script
    if not script_path.is_file():
        raise RuntimeError(f"product script not found: {script_path}")
    if not Path(cfg.python).is_file():
        raise RuntimeError(f"configured python not found: {cfg.python}")
    env = dict(os.environ)
    if cfg.uv:
        uv_dir = os.fspath(Path(cfg.uv).parent)
        env["PATH"] = uv_dir + os.pathsep + env.get("PATH", "")
    return subprocess.run(
        [cfg.python, os.fspath(script_path), *args],
        cwd=base,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
