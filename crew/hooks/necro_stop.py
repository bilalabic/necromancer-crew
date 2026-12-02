"""Stop hook for Notebook Necromancer.

Runs the product's `scripts/run_task_tests.py` once per distinct set of uncommitted code
changes and reports recorded lint failures. For `necro-*` agents, failures make the agent
take another turn (stdout `{"decision": "block", ...}`) up to two continuations; after that,
and for every other agent, the hook only warns (exit 1). Chats of other agents are skipped.

Usage: necro_stop.py [--config <config.json>]   (hook event JSON on stdin)
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import Any

import necro_hooklib as lib

HOOK_NAME = "necro-stop"
CODE_SUFFIXES = frozenset({".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".sql"})
TEST_TIMEOUT_SECONDS = 240.0
MAX_CONTINUATIONS = 2
MAX_HASHED_BYTES = 5_000_000
AGENT_PREFIX = "necro-"


def changed_code_files(repo: Path) -> list[PurePosixPath]:
    """Uncommitted code files (tracked and untracked), from `git status`."""
    result = subprocess.run(
        ["git", "-C", str(repo), "status", "--porcelain=v1", "-z", "-uall"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdin=subprocess.DEVNULL,
        timeout=60,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"git status failed in {repo}: {lib.tail(result.stderr, 3)}")
    entries = result.stdout.split("\0")
    names: set[str] = set()
    index = 0
    while index < len(entries):
        entry = entries[index]
        index += 1
        if len(entry) < 4:
            continue
        names.add(entry[3:])
        if entry[0] in "RC" and index < len(entries):  # rename/copy: the next entry is the origin
            index += 1
    files: list[PurePosixPath] = []
    for name in sorted(names):
        path = PurePosixPath(name)
        if path.suffix.lower() in CODE_SUFFIXES and not lib.SKIP_PARTS.intersection(path.parts):
            files.append(path)
    return files


def fingerprint(repo: Path, files: Sequence[PurePosixPath]) -> str:
    parts: list[bytes] = []
    for path in files:
        parts.append(path.as_posix().encode("utf-8"))
        target = repo / path
        try:
            data = target.read_bytes()[:MAX_HASHED_BYTES] if target.is_file() else b"<missing>"
        except OSError:
            data = b"<unreadable>"
        parts.append(data)
    return lib.stable_hash(parts)


def live_lint_failures(state: dict[str, Any]) -> dict[str, str]:
    """Recorded lint failures whose file still exists unchanged since the failed run."""
    recorded = state.get("lint_failures")
    live: dict[str, str] = {}
    if not isinstance(recorded, dict):
        return live
    for key, entry in recorded.items():
        if not isinstance(entry, dict):
            continue
        path = Path(key)
        try:
            unchanged = path.is_file() and path.stat().st_mtime_ns == entry.get("mtime")
        except OSError:
            unchanged = False
        if unchanged:
            live[key] = str(entry.get("output", ""))
    return live


def body(payload: dict[str, Any], io: lib.HookIO, config_path: Path | None) -> int:
    role = lib.agent_role_of(payload)
    if not role.startswith(AGENT_PREFIX):
        return 0
    cfg = lib.load_config(config_path)
    state = lib.read_state(cfg.state_path)
    lint = live_lint_failures(state)
    files = changed_code_files(cfg.product_repo)
    if not files and not lint:
        return 0

    problems: list[str] = []
    if files:
        current = fingerprint(cfg.product_repo, files)
        if state.get("tested_fingerprint") != current:
            try:
                result = lib.run_product_script(cfg, "run_task_tests.py", [], TEST_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired:
                print(
                    f"{HOOK_NAME}: run_task_tests.py timed out after "
                    f"{TEST_TIMEOUT_SECONDS:.0f}s; run it by hand.",
                    file=io.stderr,
                )
                return 1
            state["tested_fingerprint"] = current
            state["tests_ok"] = result.returncode == 0
            state["tests_output"] = lib.tail(result.stderr + "\n" + result.stdout)
            state["tests_exit"] = result.returncode
        if state.get("tests_ok") is False:
            problems.append(
                f"run_task_tests.py failed (exit {state.get('tests_exit')}):\n"
                f"{state.get('tests_output', '')}"
            )
    for key, output in sorted(lint.items()):
        problems.append(f"lint_python.py failed for {key}:\n{output}")
    lib.write_state(cfg.state_path, state)

    if not problems:
        return 0
    message = "Fix these before finishing, then stop again:\n\n" + "\n\n".join(problems)
    count = payload.get("hook_continuation_count")
    used = count if isinstance(count, int) and not isinstance(count, bool) else 0
    if used < MAX_CONTINUATIONS:
        print(json.dumps({"decision": "block", "reason": message}), file=io.stdout)
        return 0
    print(f"{HOOK_NAME}: unresolved after {used} continuations.\n{message}", file=io.stderr)
    return 1


def main(argv: Sequence[str], io: lib.HookIO) -> int:
    config_path = lib.parse_args(argv)
    return lib.run_hook(
        HOOK_NAME, lambda payload, hio: body(payload, hio, config_path), io, fail_code=1
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], lib.real_io()))
