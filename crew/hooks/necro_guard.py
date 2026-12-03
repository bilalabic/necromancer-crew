"""PreToolUse guard for Notebook Necromancer sessions.

Exit 0 allows the call. Exit 2 denies it and sends one line to the model saying what was
blocked and what to do instead. Any crash, bad payload or missing config also exits 2 (fail
closed) with a message that names this hook and the fix.

This is friction, not a complete boundary: a shell string can always be spelled in a way a
small parser misses. The checks below close the concrete bypasses found in review and keep
false positives low; they do not try to parse all of PowerShell.

Blocked:
  a. reading or writing `.env` files (`.env.example` is allowed), by file tool or shell,
     including `.env` access in interpreter code and search tools scoped to `.env`;
  b. `git push` with --force, -f, --force-with-lease or a `+refspec`, and `git -c alias.*`;
     for necro-* agents every `git push` and `gh pr merge`;
  c. recursive deletes, deletes of a directory, forced deletes with wildcards (a forced
     delete of one named file is allowed), `git clean -f`, `git reset --hard`, `find -delete`,
     a delete tool aimed at a directory, `iex` / `Invoke-Expression` and `-EncodedCommand`;
  d. writes, moves, renames and deletes of `.kiro/steering`, `.kiro/agents` and `.kiro/hooks`
     (or of `.kiro` and the repo root that contain them) in the product repo or any Task Runner
     worktree under `worktree_root`, by any agent other than `necro-architect`;
  e. necro-pm starting a sub-agent that is not in the allowed list (config `pm_subagents`),
     or starting one without naming an agent.

Usage: necro_guard.py [--config <config.json>]   (hook event JSON on stdin)
"""

from __future__ import annotations

import dataclasses
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import necro_hooklib as lib

HOOK_NAME = "necro-guard"
ARCHITECT_ROLE = "necro-architect"
PM_ROLE = "necro-pm"
NECRO_PREFIX = "necro-"
DEFAULT_PM_SUBAGENTS = (
    "necro-architect",
    "necro-builder",
    "necro-reviewer",
    "necro-tester",
    "necro-scout",
    "necro-designer",
)
# `agent_id` is deliberately absent: spawn_status/continue/steer/release use it as a run id.
SPAWN_KEYS = frozenset(
    {
        "agent",
        "agents",
        "agent_or_mode",
        "agent_name",
        "agentname",
        "subagent",
        "subagents",
        "subagent_name",
        "target_agent",
    }
)
SPAWN_TARGET_KEYS = SPAWN_KEYS | {"crew", "target_member", "backend"}
SPAWN_TOOL = re.compile(r"spawn_run|spawn_sub_agents|invoke_sub_?agent|use_subagent", re.I)
PROTECTED_SUBDIRS = ("steering", "agents", "hooks")
PROTECTED_BASENAMES = frozenset({".kiro", *PROTECTED_SUBDIRS})

WRITE_STEMS = (
    "writ",
    "edit",
    "creat",
    "replac",
    "patch",
    "append",
    "save",
    "insert",
    "mov",
    "copy",
    "renam",
    "updat",
    "modif",
)
DELETE_STEMS = ("delet", "remov", "rmdir", "unlink", "trash")
READ_STEMS = ("read", "view", "grep", "glob", "list", "search", "find", "fetch", "open", "cat")
SEARCH_TITLE_STEMS = ("search", "grep", "find")
SHELL_STEMS = ("bash", "shell", "exec", "command", "terminal", "powershell", "cmd", "run")
DELETE_WORDS = frozenset({"delete", "remove", "rm", "rmdir", "unlink"})
OP_KEYS = frozenset({"operation", "action", "mode", "command", "op", "type"})

PREFIX_COMMANDS = frozenset(
    {"sudo", "env", "command", "nohup", "time", "call", "start", "exec", "builtin", "."}
)
SHELL_WRAPPERS = frozenset({"bash", "sh", "zsh", "dash", "cmd", "wsl"})
POWERSHELLS = frozenset({"pwsh", "powershell"})
WRAPPER_COMMANDS = SHELL_WRAPPERS | POWERSHELLS
WRAPPER_FLAGS = frozenset({"-c", "/c", "/k", "-lc", "-ilc", "-cl", "-ic"})
INTERPRETER_NAMES = frozenset(
    {"node", "deno", "ruby", "perl", "php", "bun", "py", "pwsh", "powershell"}
)
INTERPRETER_VERSIONED = re.compile(r"^(python|pypy)[\d.]*$")
PRINT_COMMANDS = frozenset({"echo", "printf", "write-host", "write-output", "write-error"})
EXPRESSION_COMMANDS = frozenset({"iex", "invoke-expression"})
DELETE_COMMANDS = frozenset({"rm", "remove-item", "ri", "del", "erase", "rd", "rmdir", "rimraf"})
CMD_DELETE_COMMANDS = frozenset({"del", "erase", "rd", "rmdir"})
MOVE_COMMANDS = frozenset({"mv", "move", "move-item", "mi", "ren", "rename", "rename-item", "rni"})
COPY_COMMANDS = frozenset({"cp", "copy", "copy-item", "cpi", "xcopy", "robocopy"})
LISTING_COMMANDS = frozenset({"get-childitem", "gci", "ls", "dir"})
CD_COMMANDS = frozenset({"cd", "chdir", "set-location", "sl", "pushd", "push-location"})
SEARCH_COMMANDS = frozenset(
    {"grep", "egrep", "fgrep", "rg", "ag", "ack", "findstr", "select-string", "sls"}
)
SEARCH_VALUE_FLAGS = frozenset(
    {
        "-A",
        "-B",
        "-C",
        "-m",
        "-f",
        "--file",
        "-t",
        "-T",
        "-g",
        "-d",
        "--glob",
        "--type",
        "--max-count",
        "--include",
        "--exclude",
        "--context",
    }
)
VALUE_FLAGS = ("path", "literalpath", "destination", "newname", "value", "inputobject")
PATH_KEYS = ("path", "literalpath", "destination", "newname")
WRITE_COMMANDS = frozenset(
    {
        "set-content",
        "sc",
        "add-content",
        "ac",
        "out-file",
        "tee",
        "tee-object",
        "install",
        "new-item",
        "ni",
        "touch",
        "mkdir",
        "md",
        "truncate",
        "clear-content",
        *COPY_COMMANDS,
        *MOVE_COMMANDS,
        *DELETE_COMMANDS,
    }
)

ENV_NAME = re.compile(r"^\.env(\.[^/\\]*)?$|^\.env[*?\[]", re.IGNORECASE)
CODE_ENV = re.compile(r"""["'/\\]\.env((?:\.[\w-]+)*)(?![\w/\\-])""", re.IGNORECASE)
UNRESOLVED_PROTECTED = re.compile(
    r"[\\/]\.kiro[\\/](steering|agents|hooks)([\\/]|$)", re.IGNORECASE
)
UNRESOLVED_KIRO = re.compile(r"[\\/]\.kiro[\\/]*$", re.IGNORECASE)
CMD_SWITCHES = re.compile(r"^(?:/[A-Za-z?])+$")
POSIX_CLUSTER = re.compile(r"^[rRfvdiIuxh]+$")
EXECUTABLE_SUFFIXES = (".exe", ".cmd", ".bat", ".ps1")
SHORT_FORCE = re.compile(r"^-[A-Za-z]*f[A-Za-z]*$")


@dataclass
class Token:
    text: str
    redirect: bool = False
    piped: bool = False  # first token of a segment that follows a single `|`
    group_strings: tuple[str, ...] = ()  # string literals inside `( ... )` groups in this token


GROUP_PLACEHOLDER = "<group>"
GROUP_LITERAL = re.compile("'([^']*)'|\"([^\"]*)\"")


def _matching_paren(command: str, start: int) -> int:
    """Index of the `)` that closes the `(` at `start`, or len(command) when unclosed."""
    depth = 0
    quote = ""
    for index in range(start, len(command)):
        char = command[index]
        if quote:
            if char == quote:
                quote = ""
        elif char in "\"'":
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return index
    return len(command)


def split_segments(command: str) -> list[list[Token]]:
    """Quote-aware split into segments, flagging redirect targets.

    Boundaries are `; & | { }`, newlines, `&&` and `||`, so PowerShell call operators and script
    blocks start a new segment. A `( ... )` group (also `$( ... )`) is analysed as its own
    segment(s) and leaves a placeholder in the outer token, so the outer command keeps the
    arguments that follow the group; the group's string literals ride along on that token.
    """
    segments: list[list[Token]] = []
    tokens: list[Token] = []
    current: list[str] = []
    group_strings: list[str] = []
    has_token = False
    quote = ""
    redirect_next = False
    skip_target = False
    next_piped = False

    def flush() -> None:
        nonlocal has_token, redirect_next, skip_target, next_piped
        if has_token:
            value = "".join(current)
            if skip_target:
                skip_target = False
            else:
                piped = next_piped and not tokens
                tokens.append(Token(value, redirect_next, piped, tuple(group_strings)))
                next_piped = False
            redirect_next = False
        current.clear()
        group_strings.clear()
        has_token = False

    def end_segment(piped: bool = False) -> None:
        nonlocal tokens, next_piped
        flush()
        if tokens:
            segments.append(tokens)
        tokens = []
        next_piped = piped

    index = 0
    while index < len(command):
        char = command[index]
        if quote:
            if char == quote:
                quote = ""
            else:
                current.append(char)
        elif char in "\"'":
            quote = char
            has_token = True
        elif char == "`" and index + 1 < len(command):
            current.append(command[index + 1])
            has_token = True
            index += 1
        elif char == "(":
            close = _matching_paren(command, index)
            inner = command[index + 1 : close]
            segments.extend(split_segments(inner))
            group_strings.extend(
                m.group(1) or m.group(2) or "" for m in GROUP_LITERAL.finditer(inner)
            )
            current.append(GROUP_PLACEHOLDER)
            has_token = True
            index = close
        elif char == ">":
            if has_token and "".join(current).strip("*0123456789") == "":
                current.clear()
                has_token = False
            else:
                flush()
            while index + 1 < len(command) and command[index + 1] == ">":
                index += 1
            if index + 1 < len(command) and command[index + 1] == "&":
                skip_target = True
                index += 1
            redirect_next = True
        elif char in ";&|{})\n\r":
            single_pipe = (
                char == "|"
                and command[index + 1 : index + 2] != "|"
                and command[index - 1 : index] != "|"
            )
            end_segment(single_pipe)
        elif char.isspace():
            flush()
        else:
            current.append(char)
            has_token = True
        index += 1
    end_segment()
    return segments


def command_name(text: str) -> str:
    base = re.split(r"[\\/]", text.strip())[-1].lower()
    for suffix in EXECUTABLE_SUFFIXES:
        if base.endswith(suffix):
            return base[: -len(suffix)]
    return base


def strip_prefixes(tokens: list[Token]) -> list[Token]:
    """Drop `VAR=x`, `$var =`, `sudo`, `env`, ... and their flags so the real command is first."""
    index = 0
    while index < len(tokens):
        text = tokens[index].text
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", text) or command_name(text) in PREFIX_COMMANDS:
            index += 1
            while (
                index < len(tokens)
                and tokens[index].text.startswith("-")
                and not tokens[index].redirect
            ):
                index += 1
            continue
        if text.startswith("$"):
            attached = re.match(r"^\$[\w:.]+(?:\+|-)?=(.*)$", text)
            if attached:
                index += 1
                if attached.group(1):
                    return [Token(attached.group(1)), *tokens[index:]]
                continue
            nxt = tokens[index + 1].text if index + 1 < len(tokens) else ""
            if nxt in ("=", "+=", "-="):
                index += 2
                continue
        break
    return tokens[index:]


def is_interpreter(text: str) -> bool:
    name = command_name(text)
    return name in INTERPRETER_NAMES or INTERPRETER_VERSIONED.match(name) is not None


# Tricks that build a command name at runtime so command_name() cannot read it: an empty or
# variable `$(...)` / `${...}` sub-expression, a `%VAR%` expansion, and the `+` join in
# `'gi'+'t'`. The backtick (PowerShell) and `^` (cmd) escape characters are stripped directly.
_RUNTIME_EXPANSION = re.compile(r"\$\([^()]*\)|\$\{[^{}]*\}|%[^%\s]*%")
_STRING_CONCAT = re.compile(r"""(['"])\s*\+\s*(['"])""")


def deobfuscate(command: str) -> str:
    """A second, plain reading of a command whose name is assembled at runtime.

    `g$()it`, `g^it`, `` g`it `` and `'gi'+'t'` all read back as `git` (and `g$()h` as `gh`),
    so the git, gh and push checks can see them. This reading is used only to DETECT a hidden
    push or merge; the allow decision is still made on the real command line. Returns the input
    unchanged when it holds none of these tricks, so callers can skip the extra pass.
    """
    plain = command.replace("`", "").replace("^", "")
    plain = _RUNTIME_EXPANSION.sub("", plain)
    plain = _STRING_CONCAT.sub("", plain)
    return plain


# A command NAME must be a plain literal program name. These mean the name is assembled or
# resolved while the line runs, so no parser can know which program it starts: a variable
# (`$a`, `%V%`), a group (`('gi'+'t')`, `(-join 'g','i','t')`, `('{0}{1}' -f 'gi','t')`, `$()`),
# a cmd escape (`g^it`), a script block, or a .NET call (`[type]::Method`). Listing the string
# operators instead does not converge -- PowerShell has many ways to build one word -- so the
# name position is checked for shape, not for the tricks used.
RUNTIME_NAME_CHARS = ("$", "%", "^", "{", "}", "[", "]")


def runtime_built_name(tokens: list[Token]) -> bool:
    """True when this segment runs a command whose NAME is not a plain literal.

    Arguments after the name are required, so the segment really invokes something: a bare
    expression such as `(Get-Date)` or `$_.Name` resolves to a value nobody runs with
    arguments, while `& $a $b origin HEAD:main` and `& ('gh') pr merge 5` do.
    """
    if len(tokens) < 2:
        return False
    text = tokens[0].text
    if not text:
        return False
    if GROUP_PLACEHOLDER in text or "::" in text:
        return True
    return any(char in text for char in RUNTIME_NAME_CHARS)


RUNTIME_NAME_ADVICE = (
    "the program that runs cannot be read from this line: its name is built or resolved while "
    "the line runs (a variable, a group, `-join`, `-f`, `%VAR%`, a `^` escape, a script block "
    "or a .NET call), so it could be a git push or a gh merge. Run the program by its literal "
    "name."
)


def env_file_name(text: str) -> bool:
    """True when `text` names a `.env` or `.env.*` file other than `.env.example`."""
    value = text.strip().strip("\"'").rstrip(",;)")
    if not value:
        return False
    candidates = [value]
    if value.startswith("-") and "=" in value:
        candidates.append(value.split("=", 1)[1].strip("\"'"))
    if value.startswith("-") and ":" in value:
        candidates.append(value.split(":", 1)[1].strip("\"'"))
    for candidate in candidates:
        base = re.split(r"[\\/]", candidate.rstrip("/\\"))[-1]
        if ENV_NAME.match(base) and base.lower() != ".env.example":
            return True
    return False


def code_reads_env(text: str) -> bool:
    """True when code text names `.env` / `.env.<x>` (not `.env.example`) after a quote or slash."""
    return any(m.group(1).lower() != ".example" for m in CODE_ENV.finditer(text))


@dataclass
class Context:
    roots: list[Path]
    role: str
    bases: list[Path]

    @property
    def may_write_protected(self) -> bool:
        return self.role == ARCHITECT_ROLE

    def protected_dirs(self) -> list[Path]:
        return [root / ".kiro" / name for root in self.roots for name in PROTECTED_SUBDIRS]

    def _candidates(self, text: str) -> list[Path]:
        value = lib.clean_path_text(text)
        if not value or len(value) > 1000 or "\n" in value:
            return []
        return lib.resolve_candidate(value, self.bases)

    def in_protected(self, text: str) -> bool:
        """The path (relative paths resolved against the tool cwd) is inside a protected dir."""
        for candidate in self._candidates(text):
            if any(lib.is_inside(candidate, directory) for directory in self.protected_dirs()):
                return True
        return False

    def protected_or_ancestor(self, text: str) -> bool:
        """The path is a protected dir or any ancestor of one (`.kiro`, the repo root, its parent,
        `.kirocrew-work`, ...): moving or deleting it takes the protected dirs with it."""
        return any(
            lib.is_inside(directory, candidate)
            for candidate in self._candidates(text)
            for directory in self.protected_dirs()
        )

    def inside_kiro(self, text: str) -> bool:
        """The path is the `.kiro` of a protected root (product repo or worktree), or inside its
        steering/agents/hooks. `~/.kiro`, other projects and `.kiro/specs` or `settings` are not."""
        kiro_dirs = {lib.path_key(root / ".kiro") for root in self.roots}
        for candidate in self._candidates(text):
            if lib.path_key(candidate) in kiro_dirs or any(
                lib.is_inside(candidate, d) for d in self.protected_dirs()
            ):
                return True
        return False

    def unresolved_protected(self, text: str, leaf_too: bool = False) -> bool:
        """A path that starts with a variable or a group, so it cannot be resolved, but whose
        text still names `.kiro/steering|agents|hooks` (or the `.kiro` leaf when `leaf_too`)."""
        value = lib.clean_path_text(text)
        if not value.startswith(("$", GROUP_PLACEHOLDER)):
            return False
        if UNRESOLVED_PROTECTED.search(value):
            return True
        return leaf_too and UNRESOLVED_KIRO.search(value) is not None


@dataclass
class LineState:
    """What earlier segments of one command line did."""

    ctx: Context
    listed_recursively: bool = False
    cd_target: str = ""
    writes: bool = False


def deny(reason: str) -> str:
    return f"{HOOK_NAME}: blocked. {reason}"


def protected_reason(path: str) -> str:
    return deny(
        f"changing {path} is not allowed: .kiro/steering, .kiro/agents and .kiro/hooks in the "
        f"product repo (and its task worktrees) are changed only by the necro-architect agent. "
        f"Hand this change to necro-architect (or the human) instead of doing it yourself."
    )


def env_reason(what: str) -> str:
    return deny(
        f"{what} touches a .env file. Never read or write .env files; use .env.example for "
        f"variable names and ask the human to set real values."
    )


DELETE_ADVICE = "Delete individual files by exact path, or ask the human to remove the folder."


def split_flag_tokens(args: list[Token]) -> tuple[list[str], list[Token], dict[str, Token]]:
    """(flags, positional tokens, named value tokens such as -Path / -Destination)."""
    items = [t for t in args if not t.redirect]
    flags: list[str] = []
    positional: list[Token] = []
    named: dict[str, Token] = {}
    index = 0
    while index < len(items):
        token = items[index]
        word = token.text
        if CMD_SWITCHES.match(word):
            flags.append(word)
        elif word.startswith("-") and len(word) > 1 and not re.fullmatch(r"-\d+", word):
            flags.append(word)
            key, attached, _value = word.lstrip("-").lower().partition(":")
            canon = next((v for v in VALUE_FLAGS if len(key) >= 2 and v.startswith(key)), key)
            if attached:
                named[canon] = Token(word.split(":", 1)[1], group_strings=token.group_strings)
            elif canon in VALUE_FLAGS and index + 1 < len(items):
                named[canon] = items[index + 1]
                index += 1
        else:
            positional.append(token)
        index += 1
    return flags, positional, named


def split_flags(args: list[Token]) -> tuple[list[str], list[str], dict[str, str]]:
    """Like `split_flag_tokens`, with plain strings."""
    flags, positional, named = split_flag_tokens(args)
    return flags, [t.text for t in positional], {k: t.text for k, t in named.items()}


def is_recursive(flags: list[str]) -> bool:
    for flag in flags:
        lowered = flag.lower()
        if CMD_SWITCHES.match(flag):
            if set(lowered.replace("/", "")) & {"s", "e"}:
                return True
            continue
        if lowered == "/mir":
            return True
        if not flag.startswith("-"):
            continue
        body = lowered.lstrip("-").split(":", 1)[0]
        if flag.startswith("--"):
            if len(body) >= 3 and "recursive".startswith(body):
                return True
            continue
        if body and "recurse".startswith(body):
            return True
        if POSIX_CLUSTER.match(flag.lstrip("-")) and any(c in "rR" for c in flag):
            return True
    return False


def is_forced(flags: list[str]) -> bool:
    for flag in flags:
        lowered = flag.lower()
        if CMD_SWITCHES.match(flag):
            if "f" in lowered:
                return True
            continue
        if not flag.startswith("-"):
            continue
        body = lowered.lstrip("-").split(":", 1)[0]
        if flag.startswith("--"):
            if len(body) >= 3 and "force".startswith(body):
                return True
            continue
        if body and "force".startswith(body):
            return True
        if POSIX_CLUSTER.match(flag.lstrip("-")) and "f" in flag:
            return True
    return False


def powershell_encoded(flag: str) -> bool:
    body = flag.lower().lstrip("-/")
    alias = body == "ec" or "encodedcommand".startswith(body)
    return flag.startswith(("-", "/")) and bool(body) and alias


def analyze_command(command: str, ctx: Context, depth: int = 0) -> str | None:
    state = LineState(ctx)
    for segment in split_segments(command):
        reason = analyze_tokens(segment, state, depth)
        if reason:
            return reason
    if state.cd_target and state.writes and not ctx.may_write_protected:
        return deny(
            f"changing into {state.cd_target} and writing in the same command line is not "
            f"allowed: .kiro/steering, .kiro/agents and .kiro/hooks are changed only by the "
            f"necro-architect agent. Use absolute paths outside those folders, or hand it over."
        )
    return None


def analyze_tokens(raw_tokens: list[Token], state: LineState, depth: int) -> str | None:
    fed_by_listing = state.listed_recursively and raw_tokens[0].piped
    state.listed_recursively = False
    tokens = strip_prefixes(raw_tokens)
    if not tokens or depth > 3:
        return None
    ctx = state.ctx
    name = command_name(tokens[0].text)
    args = tokens[1:]

    if ctx.role.startswith(NECRO_PREFIX) and runtime_built_name(tokens):
        return deny(f"{RUNTIME_NAME_ADVICE} Necro agents never push or merge; the human does both.")
    if name in EXPRESSION_COMMANDS:
        return deny(
            f"`{name}` runs text as code, which hides what it does from this guard. Run the "
            f"command directly instead."
        )
    if name in POWERSHELLS and any(powershell_encoded(t.text) for t in args):
        return deny(
            f"`{name} -EncodedCommand` hides the command from this guard. Pass the command as "
            f"plain text with -Command instead."
        )
    reason = env_check(name, tokens)
    if reason:
        return reason
    if name == "git":
        reason = git_check(args, ctx.role)
        if reason:
            return reason
    if name == "gh" and ctx.role.startswith(NECRO_PREFIX):
        reason = gh_check(args)
        if reason:
            return reason
    reason = delete_check(name, args, state, fed_by_listing)
    if reason:
        return reason
    if name in LISTING_COMMANDS and is_recursive(split_flags(args)[0]):
        state.listed_recursively = True
    if not ctx.may_write_protected:
        if name in CD_COMMANDS:
            track_cd(args, state)
        if any(t.redirect for t in tokens) or name in WRITE_COMMANDS or _sed_in_place(name, args):
            state.writes = True
        reason = protected_write_check(name, tokens, state.ctx)
        if reason:
            return reason
    if name in WRAPPER_COMMANDS:
        return wrapper_check(name, args, state, depth)
    return None


def track_cd(args: list[Token], state: LineState) -> None:
    """Follow `cd`, so later relative paths resolve from there; remember a move into `.kiro`."""
    _flags, positional, named = split_flags(args)
    target = named.get("path") or named.get("literalpath") or (positional[0] if positional else "")
    if not target:
        return
    candidates = state.ctx._candidates(target)
    if state.ctx.inside_kiro(target):
        state.cd_target = target
    if candidates:
        state.ctx = dataclasses.replace(state.ctx, bases=candidates)


def _sed_in_place(name: str, args: list[Token]) -> bool:
    return name == "sed" and any(t.text.startswith(("-i", "--in-place")) for t in args)


def pattern_indexes(name: str, tokens: list[Token]) -> set[int]:
    """Indexes of the search pattern argument, which is text to look for and not a path."""
    found: set[int] = set()
    if name not in SEARCH_COMMANDS:
        return found
    explicit = False
    first_positional: int | None = None
    index = 1
    while index < len(tokens):
        token = tokens[index]
        text = token.text
        match = re.match(r"^(-e|--regexp|-pattern|--pattern)(?:[=:](.*))?$", text, re.IGNORECASE)
        if token.redirect:
            pass
        elif match:
            explicit = True
            if match.group(2) is not None:
                found.add(index)
            elif index + 1 < len(tokens):
                found.add(index + 1)
                index += 1
        elif text in SEARCH_VALUE_FLAGS:
            index += 1
        elif text.startswith("-") or (name == "findstr" and text.startswith("/")):
            pass
        elif first_positional is None:
            first_positional = index
        index += 1
    if not explicit and first_positional is not None:
        found.add(first_positional)
    return found


def env_check(name: str, tokens: list[Token]) -> str | None:
    quiet = name in PRINT_COMMANDS
    exempt = pattern_indexes(name, tokens)
    for index, token in enumerate(tokens):
        if index in exempt:
            continue
        previous = tokens[index - 1].text if index else ""
        message_value = name == "git" and re.match(r"^-[A-Za-z]*m$|^--message$", previous)
        checked = token.redirect or (index > 0 and not quiet and not message_value)
        if checked and env_file_name(token.text):
            return env_reason(f"`{name}` on {token.text}")
        if checked and any(env_file_name(s) for s in token.group_strings):
            return env_reason(f"`{name}` on a path built in a group")
    if not quiet and any(is_interpreter(t.text) for t in tokens):
        for token in tokens:
            if code_reads_env(token.text):
                return env_reason("interpreter code")
    return None


def git_check(args: list[Token], role: str = "") -> str | None:
    words = [t.text for t in args]
    index = 0
    while index < len(words):
        word = words[index]
        if (
            word == "-c"
            and index + 1 < len(words)
            and words[index + 1].lower().startswith("alias.")
        ):
            return deny(
                "defining a git alias with `git -c alias.*` can hide a force push. Run the "
                "git command itself."
            )
        if word.lower().startswith(("-calias.", "--config-env=alias.")):
            return deny("defining a git alias on the command line is not allowed.")
        if role.startswith(NECRO_PREFIX) and (
            word == "-c" or word.startswith(("-c", "--config-env", "--exec-path"))
        ):
            return deny(
                "inline git config (`git -c ...`, `--config-env`, `--exec-path`) can run "
                "programs and is not allowed for necro agents. Run the git command without it."
            )
        if word in ("-C", "-c", "--git-dir", "--work-tree", "--namespace"):
            index += 2
        elif word.startswith("-"):
            index += 1
        else:
            break
    if index >= len(words):
        return None
    sub, rest = words[index], words[index + 1 :]
    if role.startswith(NECRO_PREFIX) and sub.lower() not in GIT_BUILTINS:
        return deny(
            f"`git {sub}` is not a built-in git command (an alias or a variable), so it could "
            "hide a push. Run git commands by their full name."
        )
    sub = sub.lower()
    if sub == "push" and role.startswith(NECRO_PREFIX):
        return deny(
            f"{role} never pushes. Commit locally and report; the human pushes the branch and "
            "merges the pull request."
        )
    if sub == "push":
        for word in rest:
            lowered = word.lower()
            if (
                lowered in ("-f", "--force")
                or lowered.startswith(("--force-with-lease", "--force-if-includes"))
                or (SHORT_FORCE.match(word) and not word.startswith("--"))
                or (word.startswith("+") and len(word) > 1)
            ):
                return deny(
                    "force pushing (git push --force / -f / --force-with-lease / +refspec) is "
                    "not allowed. Push normally to a feature branch; if history diverged, "
                    "rebase or merge and ask the human before any forced update."
                )
    elif sub == "clean":
        if any(
            word == "--force" or (SHORT_FORCE.match(word) and word[:2] != "--") for word in rest
        ):
            return deny(
                "git clean -f deletes untracked files for good. Run `git clean -n` to preview "
                "and ask the human before removing anything."
            )
    elif sub == "reset" and "--hard" in rest:
        return deny(
            "git reset --hard discards uncommitted work. Use `git restore <file>` for one "
            "file, or ask the human first."
        )
    return None


GIT_ENV_ASSIGNMENT = re.compile(
    r"(?i)env:[\\{]?\s*GIT_|SetEnvironmentVariable\s*\(\s*[\"']GIT_"
    r"|(?:\benv\s+|\bset\s+|^|[\s;&|(])GIT_[A-Z0-9_]+\s*\+?="
)
# Built-in git commands. Anything else (an alias, `$var`, `%VAR%`) could hide a push.
GIT_BUILTINS = frozenset(
    [
        "add",
        "am",
        "annotate",
        "apply",
        "archive",
        "bisect",
        "blame",
        "branch",
        "bundle",
        "cat-file",
        "check-attr",
        "check-ignore",
        "check-mailmap",
        "check-ref-format",
        "checkout",
        "cherry",
        "cherry-pick",
        "clean",
        "clone",
        "commit",
        "commit-graph",
        "commit-tree",
        "config",
        "count-objects",
        "describe",
        "diff",
        "diff-files",
        "diff-index",
        "diff-tree",
        "difftool",
        "fetch",
        "for-each-ref",
        "format-patch",
        "fsck",
        "gc",
        "grep",
        "hash-object",
        "help",
        "init",
        "log",
        "ls-files",
        "ls-remote",
        "ls-tree",
        "merge",
        "merge-base",
        "merge-file",
        "mergetool",
        "mktree",
        "mv",
        "name-rev",
        "notes",
        "pull",
        "push",
        "range-diff",
        "read-tree",
        "rebase",
        "reflog",
        "remote",
        "repack",
        "replace",
        "request-pull",
        "reset",
        "restore",
        "rev-list",
        "rev-parse",
        "revert",
        "rm",
        "shortlog",
        "show",
        "show-branch",
        "show-ref",
        "sparse-checkout",
        "stash",
        "status",
        "submodule",
        "switch",
        "symbolic-ref",
        "tag",
        "update-index",
        "update-ref",
        "var",
        "verify-commit",
        "verify-tag",
        "version",
        "whatchanged",
        "worktree",
        "write-tree",
        "maintenance",
    ]
)


GH_WRITE_TEXT = re.compile(
    r"(?is)\bgh(?:\.exe)?\b.*\b(pr\b.*\bmerge|api|repo\s+sync|workflow|extension|ext|alias)\b"
)
GH_WORD = re.compile(r"(?i)\bgh(?:\.exe)?\b")


def hidden_gh_write(command: str) -> bool:
    """A gh merge or write that some other program runs: `python -c "...gh pr merge..."`,
    `echo gh pr merge 5 | cmd`, `[scriptblock]::Create('gh api ...')`."""
    if not GH_WORD.search(command):
        return False
    for segment in split_segments(command):
        tokens = strip_prefixes(segment)
        if not tokens:
            continue
        name = command_name(tokens[0].text)
        if name == "gh" or name in PRINT_COMMANDS or name in SEARCH_COMMANDS:
            continue
        if tokens[0].piped and (name in WRAPPER_COMMANDS or is_interpreter(tokens[0].text)):
            return True
        words = [t.text for t in tokens] + [s for t in tokens for s in t.group_strings]
        if any(GH_WRITE_TEXT.search(w) for w in words):
            return True
    return False


def gh_check(args: list[Token]) -> str | None:
    """Necro agents never merge or write branches through gh: the human merges every PR."""
    words = [t.text.lower() for t in args]
    positional = [w for w in words if not w.startswith("-")]
    message = (
        "necro agents may not merge pull requests or write branches through gh. Open or update "
        "the pull request and report it; the human merges."
    )
    if "pr" in positional and "merge" in positional[positional.index("pr") + 1 :]:
        return deny(message)
    if positional[:2].count("alias") or positional[:2] == ["repo", "sync"]:
        return deny(f"`gh {' '.join(positional[:2])}` is not allowed for necro agents.")
    if positional[:1] in (["extension"], ["ext"], ["workflow"]):
        return deny(
            f"`gh {positional[0]}` can run code or start workflows that write branches; it is "
            "not allowed for necro agents."
        )
    if "api" in positional[:2]:
        method = ""
        for index, word in enumerate(words):
            if word in ("-x", "--method") and index + 1 < len(words):
                method = words[index + 1]
            elif word.startswith(("-x", "--method=")) and len(word) > 2:
                method = word.split("=", 1)[-1].removeprefix("-x")
        long_flags = ("--field", "--raw-field", "--input")
        writes = method not in ("", "get") or any(
            (w.startswith("-f") and not w.startswith("--"))  # -f, -F, -fkey=v, -Fkey=v
            or w in long_flags
            or w.startswith(tuple(flag + "=" for flag in long_flags))
            for w in words
        )
        if writes:
            return deny(
                "`gh api` calls that write (any method but GET, or -f/-F/--field/--input) are "
                "not allowed for necro agents; use read-only calls. The human merges."
            )
    return None


def delete_check(
    name: str, args: list[Token], state: LineState, fed_by_listing: bool = False
) -> str | None:
    texts = [t.text for t in args if not t.redirect]
    if name == "find" and "-delete" in texts:
        return deny("`find -delete` removes files in bulk. List them first and ask the human.")
    if name not in DELETE_COMMANDS:
        return None
    flags, positional, named = split_flags(args)
    targets = [*positional, *(named[k] for k in ("path", "literalpath") if k in named)]
    targets += [s for t in args for s in t.group_strings]
    cmd_style = name in CMD_DELETE_COMMANDS
    if is_recursive(flags) or (cmd_style and any(f.lower() == "/s" for f in flags)):
        return deny(f"`{name}` with a recursive flag is not allowed. {DELETE_ADVICE}")
    if fed_by_listing:
        return deny(
            f"piping a recursive listing into `{name}` deletes a whole tree. {DELETE_ADVICE}"
        )
    if is_forced(flags) and any(re.search(r"[*?]", t) for t in targets):
        return deny(f"a forced `{name}` with a wildcard is not allowed. {DELETE_ADVICE}")
    for target in targets:
        if re.search(r"[*?]", target):
            continue
        for candidate in state.ctx._candidates(target):
            if candidate.is_dir() and name not in ("rd", "rmdir"):
                return deny(f"`{name}` is aimed at the directory {candidate}. {DELETE_ADVICE}")
    return None


def token_paths(token: Token) -> list[str]:
    """The token's own text plus the string literals of any group inside it."""
    return [token.text, *token.group_strings]


def protected_write_check(name: str, tokens: list[Token], ctx: Context) -> str | None:
    flags, positional, named = split_flag_tokens(tokens[1:])
    written: list[Token] = [t for t in tokens if t.redirect]
    sources: list[Token] = []
    recursive_dests: list[Token] = []
    explicit = [named[k] for k in ("path", "literalpath") if k in named]
    if name in COPY_COMMANDS:
        if "destination" in named:
            dest: Token | None = named["destination"]
        elif name == "robocopy" and len(positional) >= 2:
            dest = positional[1]
        else:
            dest = positional[-1] if positional else None
        if dest is not None:
            written.append(dest)
            copied = [p for p in [*positional, *explicit] if p is not dest]
            kiro_source = any(
                re.split(r"[\\/]", lib.clean_path_text(p.text).rstrip("/\\"))[-1].lower()
                in PROTECTED_BASENAMES
                for p in copied
            )
            recursive = (
                is_recursive(flags)
                or name == "robocopy"
                or any(re.fullmatch(r"-[arRpv]*a[arRpv]*", f) for f in flags)
            )
            if recursive:
                recursive_dests.append(dest)
                for part in token_paths(dest):
                    if ctx.inside_kiro(part) or ctx.unresolved_protected(part, leaf_too=True):
                        return protected_reason(part)
                    if kiro_source and ctx.protected_or_ancestor(part):
                        return protected_reason(part)
    elif name in WRITE_COMMANDS or _sed_in_place(name, tokens[1:]):
        written += [*positional, *(named[k] for k in PATH_KEYS if k in named)]
        if name in MOVE_COMMANDS:
            has_dest = "destination" in named or "newname" in named
            sources = explicit or (positional if has_dest else positional[:-1])
        elif name in DELETE_COMMANDS:
            sources = [*positional, *explicit]
    for source in sources:
        for part in token_paths(source):
            if ctx.protected_or_ancestor(part) or ctx.unresolved_protected(part):
                return protected_reason(part)
    for target in written:
        for part in token_paths(target):
            candidates = [part]
            if part.startswith("-") and ":" in part:
                candidates.append(part.split(":", 1)[1])
            for candidate in candidates:
                if ctx.in_protected(candidate) or ctx.unresolved_protected(candidate):
                    return protected_reason(candidate)
    return None


def wrapper_check(name: str, args: list[Token], state: LineState, depth: int) -> str | None:
    texts = [t.text for t in args]
    lowered = [t.lower() for t in texts]
    sub: list[Token] = []
    if name == "wsl" and "--" in texts:
        sub = args[texts.index("--") + 1 :]
    else:
        for index, word in enumerate(lowered):
            powershell_command = (
                name in POWERSHELLS
                and word.startswith("-")
                and len(word) >= 2
                and "command".startswith(word[1:])
            )
            if word in WRAPPER_FLAGS or powershell_command or re.fullmatch(r"-[a-z]*c", word):
                sub = args[index + 1 :]
                break
    if sub:
        reason = analyze_tokens(sub, state, depth + 1)
        if reason:
            return reason
    for token in sub or args:
        if re.search(r"\s|[;&|(){}]", token.text) and len(token.text) > 3:
            reason = analyze_nested(token.text, state, depth + 1)
            if reason:
                return reason
    return None


def analyze_nested(command: str, state: LineState, depth: int) -> str | None:
    for segment in split_segments(command):
        reason = analyze_tokens(segment, state, depth)
        if reason:
            return reason
    return None


def classify(name: str) -> str:
    """'write', 'delete', 'read', 'shell' or 'unknown' from a tool name or a title verb."""
    text = name.strip()
    if not text:
        return "unknown"
    first = text.split(None, 1)[0].lower().rstrip(":")
    if first in ("running", "run", "executing"):
        return "shell"
    subject = first if " " in text else text.lower()
    if any(stem in subject for stem in DELETE_STEMS):
        return "delete"
    if any(stem in subject for stem in WRITE_STEMS):
        return "write"
    if any(stem in subject for stem in SHELL_STEMS):
        return "shell"
    if any(stem in subject for stem in READ_STEMS):
        return "read"
    return "unknown"


def title_rest(name: str) -> str:
    parts = name.strip().split(None, 1)
    return parts[1] if len(parts) == 2 else ""


def delete_requested(tool_input: dict[str, Any]) -> bool:
    for key, text in lib.walk_strings(tool_input):
        if key.lower() in OP_KEYS and text.strip().lower() in DELETE_WORDS:
            return True
    return False


def build_context(payload: dict[str, Any], cfg: lib.Config) -> Context:
    tool_input = lib.tool_input_of(payload)
    role = lib.agent_role_of(payload)
    bases: list[Path] = []
    for text in (lib.input_cwd(tool_input), str(payload.get("cwd") or "")):
        if text and Path(text) not in bases:
            bases.append(Path(text))
    if role.startswith("necro-") and cfg.product_repo not in bases:
        bases.append(cfg.product_repo)
    return Context(roots=cfg.roots(), role=role, bases=bases)


def title_targets(name: str, kind: str) -> tuple[list[str], list[str]]:
    """(paths, commands) read from the call title, used only when there is no tool_input."""
    paths: list[str] = []
    commands: list[str] = []
    if " " not in name.strip():
        if kind in ("shell", "unknown") and name:
            commands.append(name)
        return paths, commands
    rest = title_rest(name)
    first_word = name.strip().split(None, 1)[0].lower()
    if kind in ("write", "delete", "read"):
        if kind == "read" and first_word.startswith(SEARCH_TITLE_STEMS):
            rest = re.sub(r"""(["']).*?\1""", " ", rest)  # quoted search text is not a path
        paths.extend(rest.split())
        paths.append(rest)
    elif kind == "shell":
        commands.append(rest)
    if kind in ("shell", "unknown"):
        commands.append(name)
    elif not first_word.endswith("ing"):
        # A title that is not "<Verb>ing <target>" is a bare command line such as
        # "Remove-Item -Recurse x" whose first word only looks like a file verb.
        commands.append(name)
    return paths, commands


def obfuscated_reason(command: str, ctx: Context) -> str | None:
    """Re-run the git and gh checks on a command whose name is built at runtime.

    `analyze_command` reads `command_name(...)`, so `& "g$()it" "pu$()sh" ...`, `g^it`,
    `` g`it `` or `'gi'+'t'` slip past it (the name is not literally `git`/`gh`). Here the
    escapes and joins are removed first, then the same git/gh checks run on the plain reading.
    Only the extra reading; a command with no such trick deobfuscates to itself and is skipped.
    """
    plain = deobfuscate(command)
    if plain == command:
        return None
    necro = ctx.role.startswith(NECRO_PREFIX)
    if necro and GIT_ENV_ASSIGNMENT.search(plain):
        return deny(
            "setting GIT_* environment variables (config, pager, exec path, git dir) can "
            "run programs or redirect git, and is not allowed for necro agents."
        )
    if necro and hidden_gh_write(plain):
        return deny(
            "this line hands a gh merge or write to another program with a runtime-built name. "
            "Necro agents never merge; the human merges."
        )
    # The plain reading holds literal `git`/`gh`, so the normal pass -- with its wrapper
    # recursion and its force-push and gh-merge checks -- can read it. This catches an
    # obfuscated ARGUMENT under a literal name, such as `git pu^sh --force origin main`,
    # which `runtime_built_name` does not see because the name itself is plain.
    return analyze_command(plain, ctx)


def check(payload: dict[str, Any], cfg: lib.Config) -> str | None:
    """The deny reason for this call, or None to allow it."""
    tool_input = lib.tool_input_of(payload)
    raw_name = payload.get("tool_name")
    name = raw_name if isinstance(raw_name, str) else ""
    ctx = build_context(payload, cfg)
    kind = classify(name)

    paths = lib.input_paths(tool_input)
    commands = lib.input_commands(tool_input)
    if not tool_input:
        title_paths, title_commands = title_targets(name, kind)
        paths += title_paths
        commands += title_commands

    if ctx.role == PM_ROLE:
        reason = spawn_reason(name, tool_input, cfg)
        if reason:
            return reason

    for path in paths:
        if env_file_name(path):
            return env_reason(f"{name or 'this tool call'} on {path}")
    for command in commands:
        if ctx.role.startswith(NECRO_PREFIX) and GIT_ENV_ASSIGNMENT.search(command):
            return deny(
                "setting GIT_* environment variables (config, pager, exec path, git dir) can "
                "run programs or redirect git, and is not allowed for necro agents."
            )
        if ctx.role.startswith(NECRO_PREFIX) and hidden_gh_write(command):
            return deny(
                "this line hands a gh merge or write to another program (a pipe into a shell, "
                "inline code, a script block). Necro agents never merge; the human merges."
            )
        reason = analyze_command(command, ctx)
        if reason:
            return reason
        reason = obfuscated_reason(command, ctx)
        if reason:
            return reason

    writing = kind == "write" or lib.has_content_key(tool_input)
    deleting = kind == "delete" or delete_requested(tool_input)
    if (writing or deleting) and not ctx.may_write_protected:
        for path in paths:
            if ctx.in_protected(path) or (deleting and ctx.protected_or_ancestor(path)):
                return protected_reason(path)
    if deleting:
        for path in paths:
            for candidate in lib.resolve_candidate(path, ctx.bases):
                if candidate.is_dir():
                    return deny(
                        f"the delete tool is aimed at the directory {candidate}. {DELETE_ADVICE}"
                    )
    return None


def allowed_subagents(cfg: lib.Config) -> list[str]:
    value = cfg.extra.get("pm_subagents")
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return [str(v) for v in value]
    return list(DEFAULT_PM_SUBAGENTS)


def spawn_targets(tool_input: dict[str, Any]) -> list[str]:
    """Agent names a spawn call asks for (agent / agents / agent_or_mode, also inside tasks[])."""
    return [
        text.strip()
        for key, text in lib.walk_strings(tool_input)
        if key.lower() in SPAWN_TARGET_KEYS and text.strip()
    ]


def task_without_agent(tool_input: dict[str, Any]) -> bool:
    """A `tasks` list whose entries name no agent, with no call-level agent either."""
    top = any(key.lower() in SPAWN_TARGET_KEYS and value for key, value in tool_input.items())
    tasks = tool_input.get("tasks")
    if top or not isinstance(tasks, list):
        return False
    for item in tasks:
        if isinstance(item, str):
            return True
        if isinstance(item, dict) and not any(
            key.lower() in SPAWN_TARGET_KEYS and value for key, value in item.items()
        ):
            return True
    return False


def spawn_reason(name: str, tool_input: dict[str, Any], cfg: lib.Config) -> str | None:
    """Deny a necro-pm sub-agent spawn that names no agent or one outside the allowed list."""
    targets = spawn_targets(tool_input)
    if not targets and not SPAWN_TOOL.search(name):
        return None
    allowed = ", ".join(allowed_subagents(cfg))
    if not targets or task_without_agent(tool_input):
        return deny(
            f"necro-pm must name the sub-agent it starts; the default agent is not allowed. "
            f"Allowed: {allowed}."
        )
    for target in targets:
        if target not in allowed_subagents(cfg):
            return deny(
                f"necro-pm may only start these sub-agents: {allowed}. '{target}' is not "
                f"one of them; pick an allowed agent or hand the work back to the human."
            )
    return None


def body(payload: dict[str, Any], io: lib.HookIO, config_path: Path | None) -> int:
    cfg = lib.load_config(config_path)
    reason = check(payload, cfg)
    if reason:
        print(reason, file=io.stderr)
        return 2
    return 0


def main(argv: Sequence[str], io: lib.HookIO) -> int:
    config_path = lib.parse_args(argv)
    return lib.run_hook(
        HOOK_NAME, lambda payload, hio: body(payload, hio, config_path), io, fail_code=2
    )


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], lib.real_io()))
