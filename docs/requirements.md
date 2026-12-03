# Requirements

Requirement IDs for the scripts and hooks in this repo. Each test names the ID it covers in its
docstring, e.g. `Covers sync R2.`, the same convention the product repo uses for its specs.

## sync: `scripts/sync_crew.py`

| ID | Requirement |
| --- | --- |
| R1 | Converts every product agent in `.kiro/agents` to Crew's format: same model, permission rules copied (with the R9 adaptation only), prompt and resources rewritten to absolute `file:///` URIs, no V2 fields. |
| R2 | Idempotent: a second run reports every agent unchanged and rewrites no file. |
| R3 | `--dry-run` prints a unified diff per changed file and writes nothing. |
| R4 | `--check` exits 1 when anything would change, 0 otherwise. |
| R5 | Refuses to overwrite a same-named file it did not write, unless `--force`. |
| R6 | Merges Crew-only additions from `crew/agents/overlays.json`; an overlay for an unknown agent is an error. |
| R7 | Lists every rule Crew does not carry as written. |
| R8 | The output passes `kirocrew agent validate` before anything is written. |
| R9 | Every shell pattern `git <sub>...` in a rule's `match` or `exclude` gets `git -C <repo> <sub>...` twins that name the product repo and this repo literally (backslash and slash spelling), so an agent running as a Crew sub-agent outside the repo can run exactly the git commands its rules allow, and no others. Inline git config is left to necro-guard (hooks R10). |

## hooks: `crew/hooks/`

| ID | Requirement |
| --- | --- |
| R1 | PreToolUse denies reading or writing `.env` files (`.env.example` is allowed). |
| R2 | PreToolUse denies `git push --force` in every spelling for every agent. For necro-* agents it denies every `git push`, any git alias or variable in place of a git command, and every way to merge or write a branch through gh (`gh pr ... merge`, `gh alias`, `gh repo sync`, `gh extension`, `gh workflow`, any `gh api` call that is not a GET): necro agents commit locally, the human pushes branches and merges pull requests. It also denies, for necro-* agents, any segment whose command-name position is not a plain literal: a token carrying `$`, `%`, `^`, `{`, `}`, `[`, `]`, a `( ... )` group or `::` with an argument after it, so a name assembled while the line runs (`& $a $b`, `& ('gh') pr merge`, `& (-join('g','i','t'))`, `& ('{0}{1}' -f 'gi','t')`, `g^it`, `g%z%it`) cannot hide a push or a merge. A bare expression with no argument (`(Get-Date)`, `$_.Name`) is allowed. |
| R3 | PreToolUse denies destructive deletes: recursive deletes, deletes of a directory, and forced deletes with wildcards, in POSIX and PowerShell/cmd spelling. A forced delete of one named file is allowed. |
| R4 | PreToolUse denies writes to `.kiro/steering`, `.kiro/agents` and `.kiro/hooks` of the product repo and its Task Runner worktrees by any agent except necro-architect. |
| R5 | PreToolUse limits necro-pm's sub-agent spawns to the six specialist agents. |
| R6 | PostToolUse runs the product's lint script after a `.py` write and records failures. |
| R7 | Stop runs the smoke tests for changed code; a failure makes a necro-* agent take another turn, at most twice. |
| R8 | A broken hook fails closed with a clear message naming the hook and the fix, and blocks only the call it was checking. |
| R9 | PreToolUse allows only two push forms, each as its own command: `git [-C <absolute repo>] push [-u] origin <name>:<name2>` with plain branch names and a destination other than `main` (any session), and `git [-C <absolute repo>] push origin main`. Every other push spelling (including one split across lines or one whose `-C` path contains `$` or a backtick), any git alias or variable in place of a git command, the word `push` passed to anything other than `git` (except printing and search commands), a line that mentions git and runs a command through a variable, a group, a script block, an alias, a launcher (`iex`, `Set-Alias`, `Start-Process`, `xargs`, ...), a pipe into a shell or interpreter, or a code runner's inline code (`python -c`, `pythonw`, `node -e`, `npx -c`, `Rscript -e`, ...), any token outside git and print/search commands that reads `git ... push`, a `GIT_*` environment assignment, git calls that run another command (`rebase -x/-i`, `bisect run`, `submodule foreach`, `difftool`, `mergetool`, `filter-branch`, `--upload-pack`, `--receive-pack`, `--exec`, `ext::` URLs, `-c`/`--config-env` on a key git runs as a program), and `git config` writes, renames or `edit` on alias, push, remote, branch-tracking, url, include, submodule, protocol or program keys are denied for everyone. The main push passes only from the main chat session (no necro-* role, sub-agent or Task Runner run), in notebook-necromancer or necromancer-crew (not a Task Runner worktree), with `main` checked out and a clean working tree, and in notebook-necromancer only when `python scripts/verify.py` exits 0 right before the push. Independently of whether the line mentions git at all, any segment whose command-name position is not a plain literal (as in hooks R2) is denied for every session, including inside `cmd /c` and `powershell -c`, because a name built while the line runs hides which program starts. Crew's built-in protected-branch rule still applies on top. The residual risk this leaves is recorded in `docs/night-shift.md` section 5.6. |
| R10 | PreToolUse denies inline git configuration for necro-* agents: `git -c`, `--config-env`, `--exec-path`, and `GIT_*` environment variables set on the command line. |

## install: `scripts/install_crew.py`

| ID | Requirement |
| --- | --- |
| R1 | Merges `crew/hooks.json` into `~/.kiro/crew/hooks.json` without removing or editing entries or top-level keys it does not own. |
| R2 | Idempotent; `--dry-run` prints a diff and writes nothing. |
| R3 | Validates its inputs (product repo, interpreter, paths) and self-tests every rendered hook command before writing; aborts when either fails. |
| R4 | Installs `skills/<name>/` into `~/.kiro/crew/skills/` and never deletes or overwrites other skills. |
| R5 | Renders each command with absolute, quoted interpreter and script paths that do not depend on this repo's virtual environment. |
