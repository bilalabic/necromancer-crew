# Requirements

Requirement IDs for the scripts and hooks in this repo. Each test names the ID it covers in its
docstring, e.g. `Covers sync R2.`, the same convention the product repo uses for its specs.

## sync: `scripts/sync_crew.py`

| ID | Requirement |
| --- | --- |
| R1 | Converts every product agent in `.kiro/agents` to Crew's format: same model, permission rules copied verbatim, prompt and resources rewritten to absolute `file:///` URIs, no V2 fields. |
| R2 | Idempotent: a second run reports every agent unchanged and rewrites no file. |
| R3 | `--dry-run` prints a unified diff per changed file and writes nothing. |
| R4 | `--check` exits 1 when anything would change, 0 otherwise. |
| R5 | Refuses to overwrite a same-named file it did not write, unless `--force`. |
| R6 | Merges Crew-only additions from `crew/agents/overlays.json`; an overlay for an unknown agent is an error. |
| R7 | Lists every rule Crew does not carry as written. |
| R8 | The output passes `kirocrew agent validate` before anything is written. |

## hooks: `crew/hooks/`

| ID | Requirement |
| --- | --- |
| R1 | PreToolUse denies reading or writing `.env` files (`.env.example` is allowed). |
| R2 | PreToolUse denies `git push --force` in every spelling. |
| R3 | PreToolUse denies destructive deletes: recursive deletes, deletes of a directory, and forced deletes with wildcards, in POSIX and PowerShell/cmd spelling. A forced delete of one named file is allowed. |
| R4 | PreToolUse denies writes to `.kiro/steering`, `.kiro/agents` and `.kiro/hooks` of the product repo and its Task Runner worktrees by any agent except necro-architect. |
| R5 | PreToolUse limits necro-pm's sub-agent spawns to the six specialist agents. |
| R6 | PostToolUse runs the product's lint script after a `.py` write and records failures. |
| R7 | Stop runs the smoke tests for changed code; a failure makes a necro-* agent take another turn, at most twice. |
| R8 | A broken hook fails closed with a clear message naming the hook and the fix, and blocks only the call it was checking. |

## install: `scripts/install_crew.py`

| ID | Requirement |
| --- | --- |
| R1 | Merges `crew/hooks.json` into `~/.kiro/crew/hooks.json` without removing or editing entries or top-level keys it does not own. |
| R2 | Idempotent; `--dry-run` prints a diff and writes nothing. |
| R3 | Validates its inputs (product repo, interpreter, paths) and self-tests every rendered hook command before writing; aborts when either fails. |
| R4 | Installs `skills/<name>/` into `~/.kiro/crew/skills/` and never deletes or overwrites other skills. |
| R5 | Renders each command with absolute, quoted interpreter and script paths that do not depend on this repo's virtual environment. |
