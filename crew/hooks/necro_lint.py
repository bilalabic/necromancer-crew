"""PostToolUse lint for Notebook Necromancer.

When a tool call wrote a `.py` file inside the product repo, run the product's
`scripts/lint_python.py <files>` (ruff + mypy through uv) with the repo as working directory.
A failure is recorded in the state file so the Stop hook can report it, and the hook exits 1
(PostToolUse cannot reach the model; the failure shows on the hook's row in Crew).

Usage: necro_lint.py [--config <config.json>]   (hook event JSON on stdin)
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import necro_hooklib as lib

HOOK_NAME = "necro-lint"
LINT_TIMEOUT_SECONDS = 240.0
PY_TOKEN = re.compile(r"""[^\s"'<>|*?]+\.py\b""")


def candidate_texts(payload: dict[str, Any]) -> list[str]:
    tool_input = lib.tool_input_of(payload)
    texts = lib.input_paths(tool_input)
    name = payload.get("tool_name")
    if isinstance(name, str):
        texts.append(name)
        texts.extend(PY_TOKEN.findall(name))
        parts = name.strip().split(None, 1)
        if len(parts) == 2:
            texts.append(parts[1])
    return texts


def written_python_files(payload: dict[str, Any], cfg: lib.Config) -> list[Path]:
    """Existing `.py` files inside the product repo or a worktree that this call names."""
    tool_input = lib.tool_input_of(payload)
    bases = [Path(t) for t in (lib.input_cwd(tool_input), str(payload.get("cwd") or "")) if t]
    bases.append(cfg.product_repo)
    found: dict[str, Path] = {}
    for text in candidate_texts(payload):
        value = lib.clean_path_text(text)
        if not value.lower().endswith(".py"):
            continue
        for candidate in lib.resolve_candidate(value, bases):
            if (
                candidate.is_file()
                and cfg.root_of(candidate) is not None
                and not lib.SKIP_PARTS.intersection(candidate.parts)
            ):
                found.setdefault(lib.path_key(candidate), candidate)
                break
    return list(found.values())


def body(payload: dict[str, Any], io: lib.HookIO, config_path: Path | None) -> int:
    cfg = lib.load_config(config_path)
    files = written_python_files(payload, cfg)
    if not files:
        return 0
    names = [lib.path_key(f) for f in files]
    groups: dict[str, tuple[Path, list[Path]]] = {}
    for file in files:
        root = cfg.root_of(file) or cfg.product_repo
        groups.setdefault(lib.path_key(root), (root, []))[1].append(file)
    results: list[subprocess.CompletedProcess[str]] = []
    try:
        for root, group in groups.values():
            results.append(
                lib.run_product_script(
                    cfg, "lint_python.py", [str(f) for f in group], LINT_TIMEOUT_SECONDS, root
                )
            )
    except subprocess.TimeoutExpired:
        print(
            f"{HOOK_NAME}: lint_python.py timed out after {LINT_TIMEOUT_SECONDS:.0f}s for "
            f"{', '.join(f.name for f in files)}; run it by hand.",
            file=io.stderr,
        )
        return 1

    state = lib.read_state(cfg.state_path)
    failures = state.get("lint_failures")
    recorded: dict[str, Any] = failures if isinstance(failures, dict) else {}
    failed = [r for r in results if r.returncode != 0]
    if not failed:
        for key in names:
            recorded.pop(key, None)
        state["lint_failures"] = recorded
        lib.write_state(cfg.state_path, state)
        return 0

    output = lib.tail("\n".join(r.stderr + "\n" + r.stdout for r in failed))
    for path, key in zip(files, names, strict=True):
        recorded[key] = {"mtime": path.stat().st_mtime_ns, "output": output}
    state["lint_failures"] = recorded
    lib.write_state(cfg.state_path, state)
    print(
        f"{HOOK_NAME}: lint failed for {', '.join(f.name for f in files)} "
        f"(exit {failed[0].returncode}). The Stop hook will report it.\n{output}",
        file=io.stderr,
    )
    return 1


def main(argv: Sequence[str], io: lib.HookIO) -> int:
    config_path = lib.parse_args(argv)
    return lib.run_hook(
        HOOK_NAME, lambda payload, hio: body(payload, hio, config_path), io, fail_code=1
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], lib.real_io()))
