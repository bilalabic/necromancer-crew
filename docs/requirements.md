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
| R9 | Every shell pattern `git <sub>...` in a rule's `match` or `exclude` gets `git -C <repo> <sub>...` twins that name the product repo and this repo literally (backslash and slash spelling), so an agent running as a Crew sub-agent outside the repo can run exactly the git commands its rules allow, and no others. Inline git config is not restricted. |

## hooks: `crew/hooks/`

| ID | Requirement |
| --- | --- |
`necro-guard` is the only hook. It blocks exactly two things, for every session and every
agent, and allows everything else.

| ID | Requirement |
| --- | --- |
| R1 | PreToolUse denies any access to a real `.env` file (`.env`, `.env.local`, `.env.production`, `.env.*.local`, `.env.example.local`, a `.env*` glob): by file tool, by shell command, inside interpreter code, and by a search tool scoped to a `.env` path. Templates are allowed for reading and writing: a name whose last suffix is `example`, `sample` or `template` (`.env.example`, `.env.local.example`, `.env.template`). A `.env` mention that is not a path (a search pattern, a commit message, prose in the call's own `description`) is allowed, and so is a note after a path in a tool title ("Editing C:\p\.env.example (2 edits)"). |
| R2 | PreToolUse denies a force push for every session and agent: `--force`, `-f`, a short cluster containing `f`, `--force-with-lease`, `--force-if-includes`, and a `+refspec`, including inside `cmd /c` and `powershell -c`. Every other push, `main` included, is allowed from every agent. |
| R3 | Nothing else is blocked. Ordinary pushes, pull-request merges, `gh` writes, inline git config, bulk and recursive deletes, `git reset --hard`, `git clean -f`, writes to `.kiro/steering`, `.kiro/agents` and `.kiro/hooks`, sub-agent spawns, and commands whose name is assembled while the line runs all pass this hook. Crew's own denied-command rules and approval cards still apply on top. |
| R8 | A broken hook fails closed with a clear message naming the hook and the fix, and blocks only the call it was checking. |

## install: `scripts/install_crew.py`

| ID | Requirement |
| --- | --- |
| R1 | Merges `crew/hooks.json` into `~/.kiro/crew/hooks.json` without removing or editing entries or top-level keys it does not own. |
| R2 | Idempotent; `--dry-run` prints a diff and writes nothing. |
| R3 | Validates its inputs (product repo, interpreter, paths) and self-tests every rendered hook command before writing; aborts when either fails. |
| R4 | Installs `skills/<name>/` into `~/.kiro/crew/skills/` and never deletes or overwrites other skills. |
| R5 | Renders each command with absolute, quoted interpreter and script paths that do not depend on this repo's virtual environment. |
