"""PreToolUse hook: pushes are allowed only in two exact forms; `main` only from the main chat.

A tool command that pushes must be exactly one of these, as its own command (nothing chained,
no wrapper, no environment prefix, no option or redirect beyond what is shown):

  branch push   git [-C <absolute repo>] push [-u|--set-upstream] origin <name>:<name2>
                with plain branch names (letters, digits, `._/-`; no `*`, no `+`), and
                <name2> is not `main` (also not `refs/heads/main` or `heads/main`);
  main push     git [-C <absolute repo>] push origin main
                only from the main chat session (no necro-* agent role, no sub-agent
                `subagent_id`, no `parent_session_key` as Task Runner steps and sub-agents
                carry), only in a configured push repo (notebook-necromancer, necromancer-crew)
                that is not a Task Runner worktree, only with `main` checked out and a clean
                working tree, and in notebook-necromancer only when `python scripts/verify.py`
                exits 0, run by this hook right before the push.

The explicit `<name>:<name2>` makes the destination independent of `remote.<r>.push`,
`push.default` and upstream settings. Anything else that could push is denied (exit 2): any
other push spelling, a git alias or variable in place of a git command (`git p`, `git $s`,
`git %S%`), and `git config` writes to alias, push, remote, branch-tracking, url or include
keys. necro-guard additionally denies every push from a necro-* agent. Crew's built-in rule
`git-publish-push-protected-branch-name` still refuses a push to `main` until the owner waives
it for that one call; this hook can only deny, never allow past that rule.

Known limit: the hook reads the command line of one tool call. Environment variables left set
in a persistent shell by an earlier call, and pushes started by another program, are not seen.

Usage: python necro_push_gate.py [--config <config.json>]   (hook payload on stdin)
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import necro_guard as guard
import necro_hooklib as lib

HOOK_NAME = "necro-push-gate"
PROTECTED_BRANCH = "main"
VERIFY_SCRIPT = "verify.py"
# 2 git calls x 10 s + verify stays under the 300 s hook timeout in crew/hooks.json.
VERIFY_TIMEOUT_SECONDS = 240
GIT_TIMEOUT_SECONDS = 10
GIT_VALUE_OPTIONS = frozenset(
    {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--exec-path"}
)
GIT_BUILTINS = guard.GIT_BUILTINS
# `git config` keys that change what a later push writes or where it goes.
PUSH_CONFIG_KEYS = re.compile(
    r"(?i)^(alias\.|remote\.|push\.|branch\.[^.]+\.(merge|remote|pushremote)$|url\.|"
    r"include\.|includeif\.|"
    # keys whose value git runs as a program
    r"core\.(editor|pager|sshcommand|fsmonitor|hookspath|askpass)$|sequence\.editor$|pager\.|"
    r"credential\.|diff\.(external$|.*\.(command|textconv)$)|difftool\.|mergetool\.|merge\.|"
    r"filter\.|gpg\.|ssh\.|uploadpack\.|receivepack\.|protocol\.|core\.gitproxy$|submodule\.)"
)
# Options that make git start a program through a shell, by subcommand.
PROGRAM_OPTIONS: dict[str, tuple[str, ...]] = {
    "fetch": ("--upload-pack",),
    "pull": ("--upload-pack",),
    "clone": ("--upload-pack", "-u", "--template"),
    "ls-remote": ("--upload-pack",),
    "archive": ("--exec", "--remote"),
    "push": ("--receive-pack", "--exec"),
}
# A token that is itself a git push or gh write command, for example inside `python -c "..."`.
GIT_PUSH_TEXT = re.compile(r"(?is)\bgit(?:\.exe)?\b.*\bpush\b")
# Programs that run code they are given: in a line that mentions git, they could push.
CODE_RUNNERS = (
    "python",
    "pythonw",
    "py",
    "pypy",
    "node",
    "deno",
    "bun",
    "ruby",
    "perl",
    "php",
    "rscript",
    "lua",
    "npx",
    "tclsh",
    "wscript",
    "cscript",
    "mshta",
    "osascript",
)
# git subcommands, with the options that make them run another command.
EXEC_SUBCOMMANDS: dict[str, tuple[str, ...]] = {
    "rebase": ("-x", "--exec", "-i", "--interactive"),
    "bisect": ("run",),
    "submodule": ("foreach",),
    "difftool": ("",),
    "mergetool": ("",),
    "filter-branch": ("",),
}
_REPO = r"""(?:[ \t]+-C[ \t]+(?P<repo>"[^"\r\n$`]+"|'[^'\r\n$`]+'|[^\s"';|&<>`$()]+))?"""
_NAME = r"[A-Za-z0-9][A-Za-z0-9._/-]*"
MAIN_FORM = re.compile(rf"^[ \t]*git{_REPO}[ \t]+push[ \t]+origin[ \t]+main[ \t]*\Z")
BRANCH_FORM = re.compile(
    rf"^[ \t]*git{_REPO}[ \t]+push(?:[ \t]+(?:-u|--set-upstream))?[ \t]+origin[ \t]+"
    rf"(?P<src>{_NAME}):(?P<dst>{_NAME})[ \t]*\Z"
)
# Commands that run or rename other commands: with `git` anywhere in the line they could hide
# a push (`Set-Alias g git; g push`, `iex "git push"`, `Start-Process git ...`, `xargs git`).
INDIRECT_COMMANDS = frozenset(
    {
        "iex",
        "invoke-expression",
        "invoke-command",
        "icm",
        "set-alias",
        "sal",
        "new-alias",
        "nal",
        "alias",
        "doskey",
        "start-process",
        "saps",
        "start",
        "xargs",
        "call",
    }
)
GIT_WORD = re.compile(r"(?i)git")


def _runs_code(text: str) -> bool:
    name = guard.command_name(text)
    return guard.is_interpreter(text) or name.startswith(CODE_RUNNERS)


def indirect_git(command: str, depth: int = 0) -> bool:
    """A line that mentions git and runs something whose name is not a literal program."""
    if depth > 3 or not GIT_WORD.search(command):
        return False
    for segment in guard.split_segments(command):
        tokens = guard.strip_prefixes(segment)
        if not tokens:
            continue
        first = tokens[0].text
        name = guard.command_name(first)
        if (
            first.startswith(("$", "%", "(", "&", "{", "`", "["))
            or "::" in first
            or first == guard.GROUP_PLACEHOLDER
        ):
            return True
        if name in INDIRECT_COMMANDS:
            return True
        if tokens[0].piped and (name in guard.WRAPPER_COMMANDS or _runs_code(first)):
            return True  # `echo git push ... | cmd`, `... | powershell -`, `... | python`
        if guard.GIT_ENV_ASSIGNMENT.search(" ".join(t.text for t in segment)):
            return True  # `$env:GIT_EXTERNAL_DIFF='...'; git diff`
        texts = [t.text for t in tokens]
        for index, text in enumerate(texts):
            if _runs_code(text) and any(GIT_WORD.search(t) for t in texts[index + 1 :]):
                return True  # `python -c "...git..."`, `pythonw -c`, `npx -c`, `Rscript -e`
        if name != "git" and name not in PRINT_OR_SEARCH:
            words = [t.text for t in tokens[1:]] + [s for t in tokens for s in t.group_strings]
            if any(GIT_PUSH_TEXT.search(w) for w in words):
                return True  # `[scriptblock]::Create('git push ...')`, `foo "git push"`
        if name in guard.WRAPPER_COMMANDS:
            inner = _wrapped_command([t.text for t in tokens[1:]])
            if inner and indirect_git(inner, depth + 1):
                return True
    return False


# Commands that may print or search for the word `push` without running anything.
PRINT_OR_SEARCH = guard.PRINT_COMMANDS | guard.SEARCH_COMMANDS
# `git config` options that take a value, and subcommands (git 2.46+) that only read.
CONFIG_VALUE_OPTIONS = frozenset(
    {"-f", "--file", "--blob", "--type", "--default", "--comment", "--value", "--url"}
)
CONFIG_READS = frozenset(
    {
        "--get",
        "--get-all",
        "--get-regexp",
        "--get-urlmatch",
        "--list",
        "-l",
        "--show-origin",
        "--show-scope",
        "--name-only",
        "get",
        "list",
    }
)
CONFIG_SUBCOMMANDS = frozenset({"set", "unset", "rename-section", "remove-section", "get", "list"})
ALLOWED_FORMS = (
    "Allowed pushes, each as its own command: `git push origin <branch>:<branch>` (any "
    "session, never main) and `git push origin main` (main chat session only), optionally "
    "after `git -C <absolute repo>` and, for a branch, with `-u`."
)


class GitCall:
    """One git segment: the subcommand as typed and its arguments."""

    def __init__(self, sub: str, args: list[str], options: list[str] | None = None) -> None:
        self.sub = sub
        self.args = args
        self.options = options or []  # global options before the subcommand

    def runs_command(self) -> bool:
        """The call makes git run another command (rebase -x, bisect run, -c core.editor=...)."""
        for index, option in enumerate(self.options):
            if option in ("-c", "--config-env") and index + 1 < len(self.options):
                key = self.options[index + 1].split("=", 1)[0].strip("\"'")
                if PUSH_CONFIG_KEYS.match(key):
                    return True
            elif option.startswith(("-c", "--config-env=")) and option not in ("-c", "-C"):
                key = option.removeprefix("--config-env=").removeprefix("-c").split("=", 1)[0]
                if PUSH_CONFIG_KEYS.match(key.strip("\"'")):
                    return True
        triggers = EXEC_SUBCOMMANDS.get(self.sub.lower())
        program_options = PROGRAM_OPTIONS.get(self.sub.lower(), ())
        if any(
            a.split("=", 1)[0] in program_options or a.lower().startswith("ext::")
            for a in self.args
        ):
            return True
        if triggers is None:
            return False
        if "" in triggers:
            return True
        return any(a.split("=", 1)[0] in triggers or a.lower() in triggers for a in self.args)

    @property
    def unresolved(self) -> bool:
        """The subcommand is not a built-in git command: an alias, `$var` or `%VAR%`."""
        return self.sub.lower() not in GIT_BUILTINS

    def push_config_write(self) -> bool:
        """A `git config` write (or `edit`) on a key that changes pushes."""
        if self.sub.lower() != "config":
            return False
        words = [a.strip("\"'") for a in self.args]
        positional: list[str] = []
        skip = False
        for word in words:
            if skip:
                skip = False
                continue
            if word.startswith("-"):
                skip = word in CONFIG_VALUE_OPTIONS
                continue
            positional.append(word)
        if any(w.lower() in CONFIG_READS for w in words if w.startswith("-")):
            return False
        if positional[:1] == ["edit"] or "--edit" in words or "-e" in words:
            return True  # opens the whole file
        if positional and positional[0].lower() in CONFIG_SUBCOMMANDS:
            if positional[0].lower() in CONFIG_READS:
                return False
            keys = positional[1:3] if positional[0].lower() == "rename-section" else positional[1:2]
        else:
            writes = any(
                w
                in (
                    "--add",
                    "--replace-all",
                    "--unset",
                    "--unset-all",
                    "--rename-section",
                    "--remove-section",
                )
                for w in words
            )
            keys = positional[:2] if "--rename-section" in words else []
            if not keys:
                keys = positional[:1] if (len(positional) >= 2 or writes) else []
        return any(PUSH_CONFIG_KEYS.match(key) for key in keys)

    @property
    def is_push(self) -> bool:
        return self.sub.lower() == "push"


def git_calls(command: str, depth: int = 0) -> list[GitCall]:
    """Every git call in a command line, including inside `cmd /c` and `powershell -c`."""
    found: list[GitCall] = []
    if depth > 3:
        return found
    for segment in guard.split_segments(command):
        tokens = guard.strip_prefixes(segment)
        if not tokens:
            continue
        name = guard.command_name(tokens[0].text)
        words = [t.text for t in tokens[1:]]
        if name in guard.WRAPPER_COMMANDS:
            inner = _wrapped_command(words)
            if inner:
                found.extend(git_calls(inner, depth + 1))
            continue
        if name != "git":
            continue
        index = 0
        while index < len(words) and words[index].startswith("-"):
            index += 2 if words[index] in GIT_VALUE_OPTIONS else 1
        if index < len(words):
            found.append(GitCall(words[index], words[index + 1 :], words[:index]))
    return found


def _wrapped_command(words: list[str]) -> str:
    """The command a wrapper runs: after its run flag, else every word that is not a flag.

    Windows PowerShell runs positional arguments as `-Command`, flags may be abbreviated
    (`-Comm`) or clustered (`bash -xc`), so an unrecognised flag still yields the command.
    """
    for index, word in enumerate(words):
        if word.lower() in guard.WRAPPER_FLAGS or word.lower() in ("-command", "-c"):
            return " ".join(words[index + 1 :])
    return " ".join(w for w in words if not w.startswith(("-", "/")))


def _is_main(ref: str) -> bool:
    lowered = ref.lower()
    for prefix in ("refs/heads/", "heads/"):
        lowered = lowered.removeprefix(prefix)
    return lowered == PROTECTED_BRANCH


def run_git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", os.fspath(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=GIT_TIMEOUT_SECONDS,
        stdin=subprocess.DEVNULL,
        check=False,
    )


def push_repos(cfg: lib.Config) -> list[Path]:
    value = cfg.extra.get("push_repos")
    repos = [cfg.product_repo]
    if isinstance(value, list):
        repos += [Path(v) for v in value if isinstance(v, str)]
    return repos


def deny(reason: str) -> str:
    return f"{HOOK_NAME}: blocked. {reason}"


def main_session_problem(payload: dict[str, Any]) -> str | None:
    role = lib.agent_role_of(payload)
    if role.startswith(guard.NECRO_PREFIX):
        return f"{role} never pushes; the human merges a pull request into main."
    if payload.get("subagent_id") or payload.get("parent_session_key"):
        return (
            "only the main chat session may push main. Sub-agents and Task Runner runs push a "
            "named feature branch and open a pull request instead."
        )
    return None


def main_push_repo(match: re.Match[str], tool_input: dict[str, Any]) -> tuple[Path | None, str]:
    """(repo, problem) for an exact main push."""
    text = match.group("repo")
    if text:
        path = Path(text.strip("\"'"))
        if not path.is_absolute():
            return None, "use an absolute path after `git -C` for a push to main."
        return path, ""
    cwd = lib.input_cwd(tool_input)
    if not cwd or not Path(cwd).is_absolute():
        return None, (
            "cannot tell which repo this push is for. Run `git -C <repo> push origin main` or "
            "set the shell tool's working directory to the repo."
        )
    return Path(cwd), ""


def repo_problem(repo: Path, cfg: lib.Config) -> str | None:
    if cfg.worktree_root is not None and lib.is_inside(repo, cfg.worktree_root):
        return "a Task Runner worktree never pushes main; open a pull request instead."
    if not any(lib.path_key(r) == lib.path_key(repo) for r in push_repos(cfg)):
        names = ", ".join(str(r) for r in push_repos(cfg))
        return f"pushing main is only allowed for these repos: {names}."
    branch = run_git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    if branch.returncode != 0 or branch.stdout.strip() != PROTECTED_BRANCH:
        return (
            f"check out main in {repo} before pushing it, so the tree that is checked is the "
            "one that is pushed."
        )
    status = run_git(repo, "status", "--porcelain")
    if status.returncode != 0:
        return f"`git status` failed in {repo}: {lib.tail(status.stderr, 3)}"
    if status.stdout.strip():
        return (
            "the working tree is not clean (`git status --porcelain` lists changes). Commit the "
            "work, then push again."
        )
    if lib.path_key(repo) == lib.path_key(cfg.product_repo):
        return verify_problem(repo, cfg)
    return None


def verify_problem(repo: Path, cfg: lib.Config) -> str | None:
    script = repo / "scripts" / VERIFY_SCRIPT
    if not script.is_file():
        return f"{script} does not exist, so the push cannot be verified."
    try:
        result = lib.run_product_script(
            cfg, VERIFY_SCRIPT, [], timeout=VERIFY_TIMEOUT_SECONDS, root=repo
        )
    except subprocess.TimeoutExpired:
        return f"`python scripts/{VERIFY_SCRIPT}` did not finish in {VERIFY_TIMEOUT_SECONDS} s."
    except RuntimeError as exc:
        return str(exc)
    if result.returncode != 0:
        output = lib.tail(result.stdout + result.stderr, 8).replace("\n", " | ")
        return (
            f"`python scripts/{VERIFY_SCRIPT}` exited {result.returncode}; fix it before "
            f"pushing main. Last lines: {output}"
        )
    return None


def hidden_push(command: str, depth: int = 0) -> bool:
    """A `push` word run by something that is not literally `git` (`$g push`, `g push`)."""
    if depth > 3:
        return False
    for segment in guard.split_segments(command):
        tokens = guard.strip_prefixes(segment)
        if not tokens:
            continue
        name = guard.command_name(tokens[0].text)
        words = [t.text for t in tokens[1:]]
        if name in guard.WRAPPER_COMMANDS:
            inner = _wrapped_command(words)
            if inner and hidden_push(inner, depth + 1):
                return True
            continue
        if name == "git" or name in PRINT_OR_SEARCH:
            continue
        if name == "push" or any(w.lower() == "push" for w in words):
            return True
    return False


def runtime_name_problem(command: str, depth: int = 0) -> str | None:
    """Deny any segment whose command-NAME position is not a plain literal program name.

    This does not ask whether the line mentions `git`: a name built while the line runs
    (`& (-join 'g','i','t')`, `& ('{0}{1}' -f 'gi','t')`, `& $a $b`, `g$('i')t`, `g^it`) hides
    which program starts, so requiring the word `git` to appear first is itself the hole.
    Shape, not tricks: the list of ways to build one word out of parts has no end.
    """
    if depth > 3:
        return None
    for segment in guard.split_segments(command):
        tokens = guard.strip_prefixes(segment)
        if not tokens:
            continue
        if guard.runtime_built_name(tokens):
            return deny(f"{guard.RUNTIME_NAME_ADVICE} {ALLOWED_FORMS}")
        if guard.command_name(tokens[0].text) in guard.WRAPPER_COMMANDS:
            inner = _wrapped_command([t.text for t in tokens[1:]])
            if inner:
                problem = runtime_name_problem(inner, depth + 1)
                if problem:
                    return problem
    return None


def built_push_reason(command: str) -> str | None:
    """A push hidden by a runtime-built name, read from the deobfuscated command.

    Called only with the deobfuscated reading when it differs from the real command, so any
    push found here was spelled with escapes, `$()`, a `+` join or a variable. Such a push is
    always denied: a caller who wants to push can type the plain allowed form.
    """
    if indirect_git(command):
        return deny(
            "a git command here is built at runtime (escapes, `$()`, a `+` join or a "
            f"variable), so it could be a push. Run git by its plain name. {ALLOWED_FORMS}"
        )
    if hidden_push(command):
        return deny(
            "the word `push` here is built at runtime or handed to another command. Run git by "
            f"its plain name. {ALLOWED_FORMS}"
        )
    for call in git_calls(command):
        if call.runs_command() or call.unresolved or call.push_config_write() or call.is_push:
            return deny(
                "a git push is spelled here with a name built at runtime. Type the plain "
                f"allowed form instead. {ALLOWED_FORMS}"
            )
    return None


def check_command(command: str, payload: dict[str, Any], cfg: lib.Config) -> str | None:
    reason = runtime_name_problem(command)
    if reason:
        return reason
    plain = guard.deobfuscate(command)
    if plain != command:
        reason = built_push_reason(plain)
        if reason:
            return reason
    if indirect_git(command):
        return deny(
            "this line mentions git and runs a command through a variable, a group, an alias "
            f"or another launcher. Run git by its name. {ALLOWED_FORMS}"
        )
    if hidden_push(command):
        return deny(
            "this command passes the word `push` to something other than `git` (a variable, "
            f"an alias or another program). Run git by its name. {ALLOWED_FORMS}"
        )
    calls = git_calls(command)
    for call in calls:
        if call.runs_command():
            return deny(
                f"`git {call.sub}` here runs another command (rebase -x/-i, bisect run, "
                "submodule foreach, difftool, mergetool, filter-branch, or `-c` on a key git "
                "runs as a program), which could push. Run those steps directly."
            )
        if call.unresolved:
            return deny(
                f"`git {call.sub}` is not a built-in git command (an alias or a variable), so "
                "it could be a push. Run git commands by their full name."
            )
        if call.push_config_write():
            return deny(
                "`git config` changes to alias, push, remote, branch-tracking, url or include "
                "settings can redirect a later push. Make that change outside Kiro Crew."
            )
    if not any(call.is_push for call in calls):
        return None
    main_match = MAIN_FORM.match(command)
    if main_match is None:
        branch = BRANCH_FORM.match(command)
        if branch is None:
            return deny(f"this push spelling is not allowed. {ALLOWED_FORMS}")
        if _is_main(branch.group("dst")):
            return deny(f"a push to main must be exactly `git push origin main`. {ALLOWED_FORMS}")
        return None
    problem = main_session_problem(payload)
    if problem:
        return deny(problem)
    repo, problem = main_push_repo(main_match, lib.tool_input_of(payload))
    if repo is None:
        return deny(problem)
    try:
        problem = repo_problem(repo, cfg) or ""
    except subprocess.TimeoutExpired:
        problem = f"git did not answer in {GIT_TIMEOUT_SECONDS} s in {repo}."
    return deny(problem) if problem else None


def check(payload: dict[str, Any], cfg: lib.Config) -> str | None:
    tool_input = lib.tool_input_of(payload)
    commands = lib.input_commands(tool_input)
    if not tool_input:
        name = payload.get("tool_name")
        if isinstance(name, str):
            commands.append(name.removeprefix("Running: "))
    for command in commands:
        reason = check_command(command, payload, cfg)
        if reason:
            return reason
    return None


def body(payload: dict[str, Any], io: lib.HookIO, config_path: Path | None) -> int:
    reason = check(payload, lib.load_config(config_path))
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
