"""Sync the Notebook Necromancer product agents into Kiro Crew's agent directory.

The product repo keeps its agents in ``.kiro/agents`` (Kiro IDE 1.0 / kiro-cli V3 format:
``*.json`` plus ``prompts/*.md``). Kiro Crew on the KAS backend reads only
``~/.kiro/agents`` and does not shadow with a project's ``.kiro/agents``, so each product agent
is converted and written there as ``<name>.json``.

Conversion rules
----------------
* ``model`` is copied verbatim; a missing model is an error.
* ``permissions.rules`` are copied verbatim, with one Crew adaptation: every shell pattern
  ``git <sub>...`` gets ``git -C <repo> <sub>...`` twins naming the product repo and this
  repo literally, because a Crew sub-agent starts outside the repo (see
  :func:`git_dir_variants`). No V2 fields
  (``allowedTools``, ``toolsSettings``) are invented, so kiro-cli's automatic agent upgrade
  never rewrites the output.
* ``prompt`` (``file://./prompts/x.md``) and workspace-relative ``file://`` entries in
  ``resources`` become absolute ``file:///C:/...`` URIs into the product repo.
* Permission globs stay relative: they anchor at the session's working directory. They match
  product-repo paths only when that directory is the product repo (or a Task Runner worktree of
  it), so every agent with relative fs globs is listed under "Not carried", and the necro-guard
  hook enforces the protected ``.kiro`` folders and ``.env`` files by absolute path. Absolute
  globs would pin one machine's layout, and KAS's handling of them is not documented.
* Reasoning effort is not an agent field: the product sets it per model in
  ``.kiro/settings/cli.json`` (``chat.modelDefaults``), which this script does not carry.
* Agents removed from the product repo are not deleted from the target; remove their files by
  hand (they carry the ownership marker).
* Crew-only additions come from an overlay file (``crew/agents/overlays.json``), keyed by agent
  name and merged on top of the converted spec; lists are appended without duplicates.
* Ownership marker: ``description`` ends with :data:`OWNER_MARKER`. kiro-cli validates specs
  with ``deny_unknown_fields``, so a custom key is not possible. A same-named target file
  without the marker is refused unless ``--force`` is given.

Output is deterministic (indent 2, fixed key order, LF, UTF-8 without BOM). Files whose bytes
would not change are not rewritten, so a second run touches nothing.

Rules Crew cannot express are listed under "Not carried" so Crew hooks can enforce them.
The staged output is checked with ``kirocrew agent validate`` before anything is written.
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

OWNER_MARKER = " [managed by necromancer-crew]"
KEY_ORDER = (
    "name",
    "description",
    "model",
    "prompt",
    "tools",
    "includeMcpJson",
    "permissions",
    "resources",
)
GLOB_CHARS = "*?["

CREW_REPO = Path(__file__).resolve().parents[1]
DEFAULT_PRODUCT_REPO = CREW_REPO.parent / "notebook-necromancer"
DEFAULT_TARGET = Path.home() / ".kiro" / "agents"
DEFAULT_OVERLAYS = CREW_REPO / "crew" / "agents" / "overlays.json"


class SyncError(Exception):
    """A condition that must stop the sync with exit code 2."""


@dataclass(frozen=True)
class Planned:
    """One agent's rendered output and what would happen to its target file."""

    name: str
    path: Path
    text: str
    old_text: str | None

    @property
    def status(self) -> str:
        if self.old_text is None:
            return "created"
        return "unchanged" if self.old_text == self.text else "updated"


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise SyncError(f"cannot read JSON from {path}: {exc}") from exc


def _file_uri(root: Path, relative: str) -> str:
    """Absolute ``file:///`` URI of *relative* under *root*; globs are kept readable."""
    if any(ch in relative for ch in GLOB_CHARS):
        return root.as_uri() + "/" + quote(relative.replace("\\", "/").lstrip("/"), safe="/*?[]")
    return (root / relative).as_uri()


def _convert_prompt(prompt: Any, agent_file: Path) -> Any:
    if not isinstance(prompt, str) or not prompt.startswith("file://"):
        return prompt
    rel = prompt[len("file://") :]
    is_absolute = rel.startswith("/") or (len(rel) > 1 and rel[1] == ":")
    if not is_absolute:
        target = (agent_file.parent / rel).resolve()
        if not target.is_file():
            raise SyncError(f"{agent_file.name}: prompt file not found: {target}")
        return target.as_uri()
    return prompt


def _convert_resources(resources: Any, product_root: Path) -> Any:
    if not isinstance(resources, list):
        return resources
    out: list[Any] = []
    for entry in resources:
        if isinstance(entry, str) and entry.startswith("file://"):
            rel = entry[len("file://") :].removeprefix("./")
            is_absolute = rel.startswith("/") or (len(rel) > 1 and rel[1] == ":")
            out.append(entry if is_absolute else _file_uri(product_root, rel))
        else:
            out.append(entry)
    return out


def git_dir_spellings(repos: list[Path]) -> list[str]:
    """Each repo path as an agent would type it after ``git -C``: backslashes and slashes."""
    out: list[str] = []
    for repo in repos:
        resolved = str(repo.resolve())
        for spelling in (resolved, resolved.replace("\\", "/")):
            if spelling not in out and not any(ch in spelling for ch in GLOB_CHARS + " "):
                out.append(spelling)
    return out


def git_dir_variants(patterns: list[Any], repo_dirs: list[str]) -> list[Any]:
    """Each ``git <sub>...`` shell pattern followed by ``git -C <repo> <sub>...`` twins.

    A Crew sub-agent starts in its own scratch folder, not the repo, so it reaches the repo
    with ``git -C <repo> <sub>`` unless it sets the shell tool's working directory. A rule
    written for ``git diff *`` does not match that spelling, and an "everything but these"
    deny then refuses it (seen with necro-reviewer: "deny shell matching '*'", source
    agent-profile). The twins name each repo path literally: a ``*`` in place of the path
    would also match spaces, so ``git -C . commit -am log`` would pass as ``git -C * log *``.
    With a literal path the word right after it is the subcommand, so each twin keeps the
    rule's meaning: an allow allows the same subcommand, a deny denies it, an exclude
    excludes it. Paths with glob characters or spaces get no twin.
    """
    out: list[Any] = []
    for pattern in patterns:
        out.append(pattern)
        if not isinstance(pattern, str) or not pattern.startswith("git "):
            continue
        rest = pattern[len("git ") :]
        if not rest or rest[0] in "*-":
            continue  # already covers any option, or starts with an option of its own
        for repo_dir in repo_dirs:
            twin = f"git -C {repo_dir} {rest}"
            if twin not in patterns and twin not in out:
                out.append(twin)
    return out


def _with_git_dir_variants(spec: dict[str, Any], repo_dirs: list[str]) -> dict[str, Any]:
    """Add the twins to every shell rule.

    Inline git config (`git -C <repo> -c core.fsmonitor=<cmd> status`) is not handled here: a
    live probe showed Crew's gate auto-approving such a call whatever deny rule the spec held,
    so the necro-guard hook denies it (hooks R10).
    """
    rules = spec.get("permissions", {}).get("rules")
    if not isinstance(rules, list) or not repo_dirs:
        return spec
    for rule in rules:
        if not isinstance(rule, dict) or rule.get("capability") != "shell":
            continue
        for key in ("match", "exclude"):
            if isinstance(rule.get(key), list):
                rule[key] = git_dir_variants(rule[key], repo_dirs)
    return spec


def convert_agent(
    spec: dict[str, Any],
    agent_file: Path,
    product_root: Path,
    repo_dirs: list[str] | None = None,
) -> dict[str, Any]:
    """Convert one product agent spec to its Crew form (without overlay or marker)."""
    name = spec.get("name")
    if not isinstance(name, str) or not name:
        raise SyncError(f"{agent_file.name}: missing 'name'")
    if not isinstance(spec.get("model"), str) or not spec["model"]:
        raise SyncError(f"{agent_file.name}: missing 'model' (refusing to guess one)")
    out: dict[str, Any] = json.loads(json.dumps(spec))
    if "prompt" in out:
        out["prompt"] = _convert_prompt(out["prompt"], agent_file)
    if "resources" in out:
        out["resources"] = _convert_resources(out["resources"], product_root)
    return _with_git_dir_variants(out, repo_dirs or [])


def merge_overlay(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    """Merge *overlay* onto *base*: lists append without duplicates, dicts recurse."""
    merged = dict(base)
    for key, value in overlay.items():
        current = merged.get(key)
        if isinstance(current, list) and isinstance(value, list):
            merged[key] = current + [v for v in value if v not in current]
        elif isinstance(current, dict) and isinstance(value, dict):
            merged[key] = merge_overlay(current, value)
        else:
            merged[key] = value
    return merged


def render(spec: dict[str, Any]) -> str:
    """Deterministic JSON: fixed key order, indent 2, LF, trailing newline."""
    rank = {k: i for i, k in enumerate(KEY_ORDER)}
    ordered = dict(sorted(spec.items(), key=lambda kv: (rank.get(kv[0], len(rank)), kv[0])))
    return json.dumps(ordered, indent=2, ensure_ascii=False) + "\n"


def _with_marker(spec: dict[str, Any]) -> dict[str, Any]:
    description = str(spec.get("description", "")).removesuffix(OWNER_MARKER)
    return {**spec, "description": description + OWNER_MARKER}


def not_carried(spec: dict[str, Any]) -> list[str]:
    """Rules Crew/KAS does not enforce for this agent (to be covered by Crew hooks).

    Doc rows: agent-spec-fields.md, `permissions` row ("the shell and filesystem families
    never relayed as an `allow`"; "a `deny` over `<`/`>` does not stop `cmd > file`") and
    `tools` row (`@server/tool` is the only per-tool form Crew documents; sub-agent limits
    are expressed through `toolsSettings.subagent.availableAgents`, a V2 field not emitted).
    """
    name = spec["name"]
    found: list[str] = []
    subagents = [
        t for t in spec.get("tools", []) if isinstance(t, str) and t.startswith("subagent/")
    ]
    if subagents:
        found.append(
            f"{name}: tools {', '.join(subagents)} (per-agent sub-agent grants have no documented "
            "KAS form; the necro-guard PreToolUse hook enforces the allowed targets)"
        )
    rules = spec.get("permissions", {}).get("rules", [])
    relative_fs = sorted(
        {
            m
            for rule in rules
            if rule.get("capability") in {"fs_write", "fs_read"}
            for m in [*rule.get("match", []), *rule.get("exclude", [])]
            if isinstance(m, str) and m != "**" and not m.startswith(("/", "~")) and ":" not in m
        }
    )
    if relative_fs:
        found.append(
            f"{name}: {len(relative_fs)} relative fs glob(s) anchor at the session's working "
            "directory; they cover product paths only when it is the product repo or a Task "
            "Runner worktree of it"
        )
    if spec.get("includeMcpJson") is True:
        found.append(
            f"{name}: includeMcpJson reads the project's .kiro/settings/mcp.json only when the "
            "session's project folder is the product repo"
        )
    for rule in rules:
        capability, effect = rule.get("capability"), rule.get("effect")
        match = [m for m in rule.get("match", []) if isinstance(m, str)]
        if effect == "allow" and capability in {"fs_write", "fs_read", "shell"}:
            # Not a security gap: an allow that is not relayed can only make a call ask for
            # approval instead of running unprompted. Deny rules are relayed as written.
            found.append(
                f"{name}: {capability} allow x{len(match)} [{', '.join(match)}] "
                "(not relayed to KAS as allow; Crew's own gate answers it or the call asks)"
            )
        if effect == "deny" and capability == "shell" and any(c in m for m in match for c in "<>"):
            found.append(
                f"{name}: shell deny with redirect characters (does not stop `cmd > file`)"
            )
    return found


def load_overlays(path: Path | None) -> dict[str, dict[str, Any]]:
    if path is None or not path.is_file():
        return {}
    data = _load_json(path)
    if not isinstance(data, dict) or not all(isinstance(v, dict) for v in data.values()):
        raise SyncError(f"{path}: overlay file must map agent names to objects")
    return data


def plan(
    product_repo: Path,
    target: Path,
    overlays: dict[str, dict[str, Any]],
    *,
    force: bool,
    git_repos: list[Path] | None = None,
) -> tuple[list[Planned], list[str]]:
    agents_dir = product_repo / ".kiro" / "agents"
    files = sorted(agents_dir.glob("*.json"))
    if not files:
        raise SyncError(f"no agent specs found in {agents_dir}")
    planned: list[Planned] = []
    notes: list[str] = []
    seen: set[str] = set()
    repo_dirs = git_dir_spellings([product_repo, *(git_repos or [])])
    for file in files:
        raw = _load_json(file)
        if not isinstance(raw, dict):
            raise SyncError(f"{file}: agent spec must be a JSON object")
        spec = convert_agent(raw, file, product_repo.resolve(), repo_dirs)
        name = spec["name"]
        seen.add(name)
        spec = merge_overlay(spec, overlays.get(name, {}))
        notes.extend(not_carried(spec))
        text = render(_with_marker(spec))
        dest = target / f"{name}.json"
        old = dest.read_bytes().decode("utf-8") if dest.is_file() else None
        if old is not None and not force and not _is_ours(old):
            raise SyncError(f"{dest} exists and was not written by this script (use --force)")
        planned.append(Planned(name, dest, text, old))
    unknown = sorted(set(overlays) - seen)
    if unknown:
        raise SyncError(f"overlay names no product agent: {', '.join(unknown)}")
    return planned, notes


def _is_ours(text: str) -> bool:
    try:
        data = json.loads(text)
    except ValueError:
        return False
    return isinstance(data, dict) and str(data.get("description", "")).endswith(OWNER_MARKER)


def diff_for(item: Planned) -> str:
    old = [] if item.old_text is None else item.old_text.splitlines(keepends=True)
    return "".join(
        difflib.unified_diff(
            old,
            item.text.splitlines(keepends=True),
            fromfile="/dev/null" if item.old_text is None else f"a/{item.path.name}",
            tofile=f"b/{item.path.name}",
        )
    )


def validate(items: list[Planned]) -> None:
    """Run ``kirocrew agent validate`` on a staged copy of the rendered files."""
    exe = shutil.which("kirocrew")
    if exe is None:
        raise SyncError("kirocrew not found on PATH (use --no-validate to skip)")
    scratch = os.environ.get("KIROCREW_SCRATCH") or None
    with tempfile.TemporaryDirectory(dir=scratch, prefix="sync-crew-") as tmp:
        for item in items:
            (Path(tmp) / item.path.name).write_bytes(item.text.encode("utf-8"))
        proc = subprocess.run(
            [exe, "agent", "validate", tmp],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    if proc.returncode != 0:
        raise SyncError(f"kirocrew agent validate failed:\n{proc.stdout}{proc.stderr}")


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(text.encode("utf-8"))
    os.replace(tmp, path)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Sync Necromancer product agents into Kiro Crew.")
    p.add_argument("--product-repo", type=Path, default=DEFAULT_PRODUCT_REPO)
    p.add_argument("--target", type=Path, default=DEFAULT_TARGET)
    p.add_argument("--overlays", type=Path, default=DEFAULT_OVERLAYS)
    p.add_argument("--dry-run", action="store_true", help="print diffs, write nothing")
    p.add_argument("--check", action="store_true", help="exit 1 if anything would change")
    p.add_argument("--force", action="store_true", help="overwrite foreign same-named files")
    p.add_argument("--no-validate", action="store_true", help="skip 'kirocrew agent validate'")
    p.add_argument(
        "--git-repo",
        type=Path,
        action="append",
        default=None,
        help="extra repo for `git -C <repo>` twins (default: this repo; the product repo is "
        "always included)",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    try:
        overlays = load_overlays(args.overlays)
        git_repos = args.git_repo if args.git_repo is not None else [CREW_REPO]
        items, notes = plan(
            args.product_repo, args.target, overlays, force=args.force, git_repos=git_repos
        )
        if not args.no_validate:
            validate(items)
    except SyncError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    changed = [i for i in items if i.status != "unchanged"]
    for item in items:
        if args.dry_run and item.status != "unchanged":
            print(diff_for(item), end="")
        elif not (args.dry_run or args.check) and item.status != "unchanged":
            _write_atomic(item.path, item.text)
        print(f"{item.name}: {item.status}")
    if notes:
        print("Not carried to KAS as written:")
        for note in notes:
            print(f"  - {note}")
    print(
        "Not carried for any agent: reasoning effort (product .kiro/settings/cli.json "
        "chat.modelDefaults is a kiro-cli setting, not an agent field)."
    )
    return 1 if (args.check and changed) else 0


if __name__ == "__main__":
    sys.exit(main())
