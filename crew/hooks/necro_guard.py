"""PreToolUse guard for Notebook Necromancer sessions.

Exit 0 allows the call. Exit 2 denies it and sends one line to the model saying what was
blocked and what to do instead. Any crash, bad payload or missing config also exits 2 (fail
closed) with a message that names this hook and the fix.

Exactly two things are blocked, for every session and every agent:

  a. any access to a real `.env` file (`.env`, `.env.local`, `.env.production`, `.env.*.local`,
     ...), by file tool or shell, including `.env` read in interpreter code and a search tool
     scoped to `.env`. Templates are allowed: a name whose last suffix is `example`, `sample`
     or `template` (`.env.example`, `.env.local.example`, `.env.template`);
  b. force pushing: `--force`, `-f`, `--force-with-lease`, `--force-if-includes`, `+refspec`.

Nothing else is blocked. Ordinary pushes, merges, deletes, `git reset --hard`, `git clean -f`
and writes to `.kiro` are all allowed, for every agent. Pushing `main` is left to Crew's own
protected-branch rule, not to this hook.

This guard is friction against two specific accidents, not a sandbox: a shell string can
always be spelled in a way a small parser misses, and no attempt is made to read a command
whose name is assembled while the line runs.

Usage: necro_guard.py [--config <config.json>]   (hook event JSON on stdin)
"""

from __future__ import annotations

import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import necro_hooklib as lib

HOOK_NAME = "necro-guard"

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

ENV_NAME = re.compile(r"^\.env(\.[^/\\]*)?$|^\.env[*?\[]", re.IGNORECASE)
CODE_ENV = re.compile(r"""["'/\\]\.env((?:\.[\w-]+)*)(?![\w/\\-])""", re.IGNORECASE)
# A template lists variable names and holds no secret. Its LAST suffix names it as a template:
# `.env.example`, `.env.local.example`, `.env.production.sample`, `.env.template`. A name whose
# last suffix is anything else is a real env file: `.env`, `.env.local`, `.env.production`,
# `.env.development.local`, and also `.env.example.local` (a local copy of the template).
TEMPLATE_SUFFIXES = frozenset({"example", "sample", "template"})
NAME_END = re.compile(r"[\s'\"(),;]")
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


def is_env_template(suffixes: str) -> bool:
    """True when the part after `.env` (for example `.local.example`) names a template."""
    parts = [part for part in suffixes.lower().split(".") if part]
    return bool(parts) and parts[-1] in TEMPLATE_SUFFIXES


def env_file_name(text: str) -> bool:
    """True when `text` names a real `.env` file: `.env` or `.env.*`, but not a template."""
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
        # The name ends at the first character a file name here never holds: a space (a tool
        # title can trail the path with a note, "Editing C:\p\.env.example (2 edits)"), a
        # quote, a parenthesis or a separator (code such as "open('x/.env.example').read()").
        base = NAME_END.split(base, maxsplit=1)[0]
        if ENV_NAME.match(base) and not is_env_template(base[len(".env") :]):
            return True
    return False


def code_reads_env(text: str) -> bool:
    """True when code text names a real `.env` file (not a template) after a quote or slash."""
    return any(not is_env_template(m.group(1)) for m in CODE_ENV.finditer(text))


def deny(reason: str) -> str:
    return f"{HOOK_NAME}: blocked. {reason}"


def env_reason(what: str) -> str:
    return deny(
        f"{what} touches a .env file. Never read or write .env files; use .env.example for "
        f"variable names and ask the human to set real values."
    )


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


def git_check(args: list[Token]) -> str | None:
    """Force pushes only. Every other git command is allowed."""
    words = [t.text for t in args]
    index = 0
    while index < len(words):
        word = words[index]
        if word in ("-C", "-c", "--git-dir", "--work-tree", "--namespace"):
            index += 2
        elif word.startswith("-"):
            index += 1
        else:
            break
    if index >= len(words) or words[index].lower() != "push":
        return None
    for word in words[index + 1 :]:
        lowered = word.lower()
        if (
            lowered in ("-f", "--force")
            or lowered.startswith(("--force-with-lease", "--force-if-includes"))
            or (SHORT_FORCE.match(word) and not word.startswith("--"))
            or (word.startswith("+") and len(word) > 1)
        ):
            return deny(
                "force pushing (git push --force / -f / --force-with-lease / +refspec) is not "
                "allowed, because it can overwrite commits on the remote. Push normally; if "
                "history diverged, rebase or merge and ask the human before any forced update."
            )
    return None


def analyze_command(command: str, depth: int = 0) -> str | None:
    for segment in split_segments(command):
        reason = analyze_tokens(segment, depth)
        if reason:
            return reason
    return None


def analyze_tokens(raw_tokens: list[Token], depth: int) -> str | None:
    tokens = strip_prefixes(raw_tokens)
    if not tokens or depth > 3:
        return None
    name = command_name(tokens[0].text)
    args = tokens[1:]

    reason = env_check(name, tokens)
    if reason:
        return reason
    if name == "git":
        reason = git_check(args)
        if reason:
            return reason
    if name in WRAPPER_COMMANDS:
        return wrapper_check(name, args, depth)
    return None


def wrapper_check(name: str, args: list[Token], depth: int) -> str | None:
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
        reason = analyze_tokens(sub, depth + 1)
        if reason:
            return reason
    for token in sub or args:
        if re.search(r"\s|[;&|(){}]", token.text) and len(token.text) > 3:
            reason = analyze_nested(token.text, depth + 1)
            if reason:
                return reason
    return None


def analyze_nested(command: str, depth: int) -> str | None:
    for segment in split_segments(command):
        reason = analyze_tokens(segment, depth)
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


def check(payload: dict[str, Any], cfg: lib.Config) -> str | None:
    """The deny reason for this call, or None to allow it."""
    del cfg  # no configured path matters: both blocks read the call itself
    tool_input = lib.tool_input_of(payload)
    raw_name = payload.get("tool_name")
    name = raw_name if isinstance(raw_name, str) else ""

    paths = lib.input_paths(tool_input)
    commands = lib.input_commands(tool_input)
    if not tool_input:
        title_paths, title_commands = title_targets(name, classify(name))
        paths += title_paths
        commands += title_commands

    for path in paths:
        if env_file_name(path):
            return env_reason(f"{name or 'this tool call'} on {path}")
    for command in commands:
        reason = analyze_command(command)
        if reason:
            return reason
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
