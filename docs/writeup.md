# necromancer-crew: Feature Write-Up

Entry for the Kiroween 2026 **Best Kiro Crew App** prize.
Product repository: [bilalabic/notebook-necromancer](https://github.com/bilalabic/notebook-necromancer).
Live panel: [notebook-necromancer.vercel.app](https://notebook-necromancer.vercel.app).

Every count in this write-up is measured from git history, Kiro Crew's local runtime logs (`~/.kiro/crew/tasks/tasks.db`, `hooks.json`, `usage/tokens/`), and the build DAG as of **2026-12-04**.

---

## 1. The problem Crew solves here

**Notebook Necromancer** continuously watches the code and data behind scientific papers, rebuilds publication-date environments, repairs broken plumbing inside a locked-down Docker sandbox, and verifies numeric and visual claims against the paper without touching the authors' repository.

Delivering the full system for Kiroween 2026 — Next.js web panel, Supabase database with least-privilege roles and strict RLS, Docker socket gate, package-index egress proxy, repair loop, claim verifier, report/PDF generator, custom MCP server, and EC2/Vercel/Supabase deployment scripts — required disciplined parallel execution that could run unattended without drifting from the product's seven honesty invariants ([necro-rules.md](https://github.com/bilalabic/notebook-necromancer/blob/main/.kiro/steering/necro-rules.md)).

### Scope in numbers (measured 2026-12-04)

| Artifact | Measured Count | Source |
| --- | --- | --- |
| Product specs (`.kiro/specs/`) | **10 specs** (`worker-foundation`, `resolver`, `link-pulse`, `code-pulse`, `repair-loop`, `verifier`, `reports`, `web-panel`, `scheduler-events`, `necromancer-mcp`) | `.kiro/specs/*/` |
| Requirements & EARS criteria | **177 requirement groups** (`R1`–`Rn`), **1,057 numbered EARS `SHALL` criteria** | `.kiro/specs/*/requirements.md` |
| Design & plan artifacts | **4,526 lines** of `design.md`, **302 tasks** in `tasks.md`, **12** `tasks*.yaml` plans (**274 / 274 DAG steps done**, **10 / 10 plans landed**) | `.kiro/specs/*/` & live DAG |
| Product repository history | **227 commits** on `origin/main` (`6211c33`), **38 merged PRs**, **10 `archive/*` branches** | `git log origin/main`, `gh pr list` |
| Product automated test suite | **5,564 tests** (**5,178** Python pytest tests incl. **320 Hypothesis `@given`** across 103 files + **386 Playwright web tests** across 38 spec files: 262 unit + 124 E2E) | `pytest --collect-only`, CI `47365104649` |
| Crew repository (`necromancer-crew`) | **7 synced custom agents**, **11 skills** (3 original + 8 vendored), **1 fail-closed `PreToolUse` hook**, **318 pytest tests** (**5,882 tests** combined across both repos) | `uv run pytest`, `crew/` |

---

## 2. What Crew does in this project

| Crew feature | What it does for Necromancer | Where it lives |
| --- | --- | --- |
| Custom agents | Seven product agents (`pm`, `architect`, `builder`, `reviewer`, `tester`, `scout`, `designer`) converted and synced from the product repo | `scripts/sync_crew.py`, `crew/agents/overlays.json` |
| Hooks | `necro-guard` runs before every tool call for every session and agent: blocks real `.env` access (templates such as `.env.example` allowed) and force pushes, failing closed | `crew/hooks.json`, `crew/hooks/necro_guard.py`, [night-shift.md](night-shift.md#81-hooks) |
| Skills | Three original skills (`necro-task-runner`, `necro-review`, `kiroween-submission`) and eight vendored third-party skills for UI design, README polish, and diagrams | `skills/`, `crew/agents/overlays.json` |
| Scheduling and heartbeats | Zero-token Python script cron designs for CI, uptime, and stall watching; live 15-minute status digests ran via an external zero-credit operator loop | [night-shift.md](night-shift.md#3-scheduled-jobs-cronsjson) |
| Task Runner | Built the first four landed plans (`worker-foundation`, `resolver`, `code-pulse`, `necromancer-mcp` part 1) in isolated git worktrees with per-step verification and review (PRs #5–#8) | [night-shift.md](night-shift.md#5-task-runner) |
| Step-level orchestration | From 2026-12-03 15:33 +03 onward, drove the remaining plans as one dependency DAG (251 initial steps, 274 final steps — all 274/274 landed) across up to 8 parallel `necro-builder` worktrees | [night-shift.md](night-shift.md#82-step-level-orchestration) |
| Notifications | Telegram 15-minute status digests plus instant alerts on PR opens, landings, E2E results, memory pressure, and human approval asks | [night-shift.md](night-shift.md#6-telegram-notifications) |
| MCP | Shares the product's `.kiro/settings/mcp.json` servers (GitHub read-only, Playwright, Kaggle, Stitch) alongside the product's own `necromancer-mcp` package | product `.kiro/settings/mcp.json` |

### Real examples from the build

- **Custom agents:** `sync_crew.py` converts all seven workspace agents from `notebook-necromancer/.kiro/agents/*.json` into `~/.kiro/agents/*.json`, rewriting relative `prompt` and `resources` paths to absolute `file:///` URIs, merging Crew-only tools and skills from `crew/agents/overlays.json`, and validating the staged output with `kirocrew agent validate`. When sub-agents started outside the repo and invoked `git -C <repo> diff`, `necro-reviewer`'s `git diff *` allow pattern rejected the call; commit `8d5e866` added deterministic literal `git -C <repo>` twins for both repositories (forward and backslash spellings) without widening globs.
- **Hooks:** `~/.kiro/crew/hooks.json` recorded **10,471 executions** of `necro-guard` (`PreToolUse`) during the build (alongside 7,094 runs of `necro-lint`, 304 runs of `necro-stop`, and 10,471 runs of `necro-push-gate` before the hook set was simplified). After seeing false denials on ordinary PowerShell expressions and up to 23-second lint pauses, commit `9c5549b` consolidated enforcement into `necro-guard` alone, and commit `301d2c6` added last-suffix template recognition after a real session blocked inspecting `apps/web/.env.local.example`.
- **Skills:** `crew/agents/overlays.json` binds only the skills each role needs: `necro-builder` gets `necro-task-runner`, `web-design-guidelines`, and `motion-animate`; `necro-reviewer` gets `necro-review` plus design audit skills; `necro-pm` gets `kiroween-submission`; `necro-designer` gets the eight design, README, and diagram skills used to shape the "Archive after hours" web panel and repository assets.
- **Scheduling and heartbeats:** Native `HEARTBEAT.md` ticks have no per-task cadence and Crew Bot Heartbeats have a 30-minute floor that spends model credits on every wake ([night-shift.md](night-shift.md#4-heartbeats)). To preserve credits for engineering, we documented zero-token Python script crons in [night-shift.md](night-shift.md#32-proposed-entries) and ran the live 15-minute progress reporter outside git, leaving `kirocrew cron list` at zero registered jobs.
- **Task Runner:** Four foundational plans were built end-to-end by Crew's Task Runner on isolated `kirocrew/task/*` branches and landed as PRs #5–#8: `worker-foundation`, `resolver`, `code-pulse` (including the Docker sandbox, socket gate, and egress proxy), and `necromancer-mcp` part 1 — **118 completed `taskrunner_step` runs** logged in `tasks.db`.
- **Step-level orchestration:** Waiting for manual branch review between sequential Task Runner plans became the bottleneck on December 3. At 15:33 Istanbul time, the main Crew session switched to step-level DAG orchestration ([night-shift.md](night-shift.md#82-step-level-orchestration)): dispatching up to 8 concurrent `necro-builder` sub-agents into isolated worktrees, gating each step on one of 5 reset PostgreSQL databases via `scripts/verify.py`, and gating each finished plan on a read-only Opus `necro-reviewer` pass.
- **Notifications:** Crew's notification pipeline and Telegram operator channel delivered 15-minute progress digests plus instant alerts when PRs opened and merged, when `main` E2E turned green, when host memory dropped to 2.0 GB free, and when manual `.env.example` updates needed human action.
- **MCP:** Both Kiro IDE and Crew share `notebook-necromancer/.kiro/settings/mcp.json`: GitHub MCP runs in lockdown mode with write/merge/delete tools disabled, Playwright MCP drives browser verification and screenshots, Stitch MCP supplied the initial screen inventory, Kaggle MCP supports notebook access, and `packages/necromancer-mcp` provides read-only bibliographic and archive lookups (Wayback Machine, Software Heritage, Zenodo, arXiv, OpenAlex).

### Commit history

- `main` in the product repo holds one squash-merged commit per plan with a Conventional Commit title.
- `archive/*` branches (all 10 feature plans) preserve every per-step commit verbatim.
- Nothing is force-pushed. In `necromancer-crew`, every logical change lands as its own clean Conventional Commit.

---

## 3. Architecture

The setup separates **product truth** from **Crew runtime plumbing** across two public repositories under `bilalabic`:

1. **`notebook-necromancer`** owns `.kiro/steering/`, `.kiro/specs/`, `.kiro/hooks/`, `.kiro/agents/`, and `.kiro/settings/`. It has zero dependency on Kiro Crew's local installation directory.
2. **`necromancer-crew`** owns Crew-specific overlays (`crew/agents/overlays.json`), the fail-closed `PreToolUse` hook (`crew/hooks/necro_guard.py`), the 11 Crew skills (`skills/`), and two idempotent, self-testing installation scripts (`scripts/sync_crew.py`, `scripts/install_crew.py`).

![Orchestration architecture: tasks.yaml plans feed Task Runner and step-level worktrees, each verified by scripts/verify.py, reviewed by necro-reviewer, and squash-merged into main, with necro-guard covering every tool call.](assets/orchestration.svg)

![Two-repo architecture: notebook-necromancer /.kiro and necromancer-crew overlays, necro-guard hook, and 11 skills feed sync_crew.py and install_crew.py into ~/.kiro/agents and ~/.kiro/crew for Kiro Crew.](assets/crew-architecture.svg)

### Sync and install flow

```text
notebook-necromancer/.kiro/agents/*.json  ──▶  scripts/sync_crew.py  ──▶  ~/.kiro/agents/<name>.json
  (+ necromancer-crew/crew/agents/overlays.json)    [kirocrew agent validate]

necromancer-crew/crew/hooks/necro_*.py    ──▶  scripts/install_crew.py ──▶ ~/.kiro/crew/necromancer/hooks/
necromancer-crew/crew/hooks.json          ──▶    [self-test + file lock]   ~/.kiro/crew/hooks.json (merged)
necromancer-crew/skills/*/SKILL.md        ──▶    [marker-safe copy]        ~/.kiro/crew/skills/<name>/
```

**Why agents are copied rather than symlinked:** Kiro Crew on the KAS backend loads agent specifications exclusively from `~/.kiro/agents/` and does not shadow them with project-local `.kiro/agents/` files ([night-shift.md](night-shift.md#7-go-live-checklist)). Copying also lets `sync_crew.py` rewrite relative `file://./prompts/*.md` paths into absolute `file:///` URIs, inject literal `git -C <repo>` permission twins, merge `overlays.json`, and stamp each description with `[managed by necromancer-crew]` so foreign user agents are never overwritten without `--force`.

---

## 4. Safety model

Notebook Necromancer enforces its seven invariants ([necro-rules.md](https://github.com/bilalabic/notebook-necromancer/blob/main/.kiro/steering/necro-rules.md)) through layered defense rather than relying on prompts alone:

| Layer | Mechanism | What it prevents |
| --- | --- | --- |
| **Agent permission rules** | Deny-first rules in `.kiro/agents/*.json`, relayed by `sync_crew.py` | Every agent denies reading `.env*` (except `.env.example`); `necro-reviewer` is strictly read-only (`fs_write` denied on `**`, read-only `git` shell allow-list); `necro-builder` denies `git push*`, `git reset --hard*`, `rm -rf *`. |
| **Crew `PreToolUse` hook** | `necro-guard` (`crew/hooks/necro_guard.py`), exit 2 denies and fails closed on crashes or malformed JSON | Blocks any file tool, shell command, or inline interpreter script touching a real `.env` file (templates ending in `.example`, `.sample`, `.template` allowed), and blocks any force push (`--force`, `-f`, `--force-with-lease`, `--force-if-includes`, `+refspec`). |
| **Crew built-in deny rules** | Gateway `BUILTIN_DENY_PATTERNS` and `git-publish-push-protected-branch-name` | Blocks protected-branch pushes and unsafe shell push patterns on top of `necro-guard`. |
| **Read-only Opus reviewer** | `necro-reviewer` (`Opus 5.5`, `xhigh` effort) with `necro-review` skill | Reviews every completed plan diff against `necro-rules.md` before PR merge; caught a `BLOCK` in `scheduler-events` where confidential cleanup was not wired in production. |
| **Product-level isolation** | Least-privilege Postgres roles (`necro_repairer` denied `InsufficientPrivilege` on `verifier_private.claims`), `guard-claims-access` IDE hook, Docker socket gate, `network_mode: none` sandbox, verifier constant scan | Enforces blind repair, scientific-cell immutability, and data-missing honesty in code and database permissions, covered by 320 Hypothesis property-based tests across 103 files. |

**Hook visibility and operational limits:** `necro-guard` inspects the `tool_input` (and title fallback) of a single tool call. It is deliberate friction against two high-impact accidents, not an OS sandbox: a separate script whose command line does not name `.env` is outside its sightline. Because Crew reads `~/.kiro/crew/hooks.json` once at startup, `install_crew.py` runs an automated self-test against 5 payloads (allow read, block force push, block `.env`, allow plain push, fail-closed on invalid JSON), merges only `necro-*` entries under an advisory file lock, and prints a restart notice.

### Real blocked calls from live sessions

1. **Live `.env` interception during hook testing (`2026-12-03 16:33:27 UTC`):**
   An agent invoked a Python test command referencing `apps/web/.env.local.example` inside a grouped shell argument. `necro-guard` intercepted the call before execution with exit code `2`:

   ```text
   necro-guard: blocked. `uv` on a path built in a group touches a .env file. Never read or write .env files; use .env.example for variable names and ask the human to set real values.
   ```

   That false denial showed that `.env.local.example` should be treated as a template while `.env.example.local` must remain blocked — directly producing commit `301d2c6` (`fix(hooks): let necro-guard allow .env templates`) and regression tests in `tests/test_hooks_guard.py`.

2. **Force-push block verification (`2026-12-02 23:46:21 UTC`):**
   Testing `git push --force` against the installed hook exited `2` with:

   ```text
   necro-guard: blocked. force pushing (git push --force / -f / --force-with-lease / +refspec) is not allowed. Push normally to a feature branch; if history diverged, rebase or merge and ask the human before any forced update.
   ```

---

## 5. The night shift

The original night-shift plan ([night-shift.md](night-shift.md) §1–§7) queued up to three concurrent Task Runner runs on independent specs while the owner slept, running `uv run python scripts/verify.py` after each step and reviewing finished branches in the morning. Mid-day on December 3, after the first four plans proved the mechanics, we transitioned to step-level DAG orchestration across eight worktrees (`slot1`–`slot8`) to eliminate idle wait between plans.

### Measured build numbers (from `tasks.db`, `usage/tokens/`, and GitHub PRs)

| Phase / Metric | Measured Result | Evidence |
| --- | --- | --- |
| **Task Runner plans landed** | **4 plans** (`worker-foundation` PR #5, `resolver` PR #6, `code-pulse` PR #7, `necromancer-mcp` part 1 PR #8) | `gh pr list` (#5–#8) |
| **Task Runner steps (`tasks.db`)** | **123 steps** logged: **118 done**, **1 failed**, **4 cancelled** | `~/.kiro/crew/tasks/tasks.db` (`kind='taskrunner_step'`) |
| **Step-level DAG completion** | **274 / 274 steps done** across all **10 / 10 feature plans** (`10` `archive/*` branches, `38` merged PRs on `main`) | Live DAG & `git branch -r` |
| **Landing PRs during Crew orchestration** | **PR #9** (sandbox host-arch fix), **PR #10** (`necromancer-mcp` part 2), **PR #11** (engine RLS policies) | `gh pr list` (#9–#11) |
| **Reviewer gate catches** | `necro-reviewer` blocked `scheduler-events` on confidential cleanup wiring, plus caught sandbox/RLS/test issues converted into tracked fix steps | Local orchestrator review log |
| **Credits spent vs. 8,000 budget** | **7,332.10 credits** logged by Crew across **967 turns**; combined with Kiro IDE spec sessions, the 8,000-credit budget ran out on Dec 3 | `~/.kiro/crew/usage/tokens/2026-12-*.jsonl` |

### Sanitized Telegram notification log excerpt (2026-12-03)

```text
[18:18:44 UTC] Velocity report (21:19 +03)
  Slots: 8/8 busy, +1 lint helper. 1 builder waiting on host memory.
  Pace: 14 steps/hour (previous hour: 18). Progress: 94/251 steps.

[19:16:00 UTC] Host memory critically low: Available memory is down to 2.0 GB.
[19:22:49 UTC] Landed on main: PR #9 (code-pulse sandbox host-architecture fix), 1 squash commit.
[19:23:01 UTC] Host memory pressure resolved: Available memory recovered to 4.4 GB free.
[19:26:16 UTC] E2E green on main (ba534a8): golden path passed.
[19:47:02 UTC] Landed on main: PR #10 (necromancer-mcp part 2), 1 squash commit.
[20:06:40 UTC] PR #11 opened: engine RLS policies matching role grants.
[20:22:42 UTC] Chat stopped with an error (8,000-credit budget exhausted -> handoff checkpoint).
```

*(Full Telegram history stays in local operator logs rather than git to keep personal chat metadata out of a public repository.)*

---

## 6. Install and reproduce

Prerequisites: Windows 11 (PowerShell) or Linux/macOS, [Kiro Crew](https://kiro.dev/docs/crew) 0.14.1+, Git, Python 3.12, and [uv](https://docs.astral.sh/uv/). Full option details are in [README.md](../README.md).

```powershell
git clone https://github.com/bilalabic/notebook-necromancer.git
git clone https://github.com/bilalabic/necromancer-crew.git
cd necromancer-crew
uv sync
python scripts/sync_crew.py --dry-run
python scripts/sync_crew.py
python scripts/install_crew.py --dry-run
python scripts/install_crew.py
```

Restart Kiro Crew after `install_crew.py` so the gateway reloads `~/.kiro/crew/hooks.json`. Run Crew sessions with `notebook-necromancer` as the project folder so `.kiro/steering/` and relative permission globs apply.

Verify locally:

```powershell
uv run ruff check .
uv run ruff format --check .
uv run mypy scripts crew/hooks tests
uv run pytest                             # 318 pytest tests in this repo
python scripts/sync_crew.py --check       # exit 0 when ~/.kiro/agents matches
kirocrew agent validate                   # Crew's schema check on ~/.kiro/agents
```

---

## 7. Kiro surfaces compared

| Surface | Where it excelled in this build | Concrete example |
| --- | --- | --- |
| **Kiro IDE** | Interactive specification, architecture trade-offs, steering design, and save-triggered IDE hooks | Authored the complete `/.kiro` foundation: 6 steering docs, 10 specs (177 requirements / 1,057 EARS criteria, 4,526 lines of `design.md`), 7 agent definitions, and 5 IDE hooks (`guard-claims-access`, `lint-python-on-save`, `task-smoke-tests`, `update-architecture-doc`, `validate-recipe-on-create`). |
| **Kiro CLI** | Deterministic agent schema validation, model effort defaults, and headless execution engine underneath Crew | Standardized all 7 agents on the strict V3 schema, configured per-model reasoning effort in `.kiro/settings/cli.json` (`Opus 5.5` → `xhigh`, `Sonnet 5.5` → `high`, `Haiku 5.5` → `low`), and validated synced specs via `kirocrew agent validate`. |
| **Kiro Crew** | Parallel multi-agent delivery, isolated git worktrees, fail-closed `PreToolUse` safety hooks, vendored skill overlays, and Telegram ops | Ran 118 completed Task Runner steps (PRs #5–#8) and 8-worktree DAG orchestration while `necro-guard` screened 10,471 tool calls and `necro-designer` applied vendored design/README/diagram skills. |

**Key takeaway:** Kiro IDE excelled at high-leverage design (turning domain honesty rules into testable EARS requirements and steering invariants). Kiro Crew excelled at sustained parallel execution once specs and verification commands existed. Kiro CLI bound the two together through one shared V3 agent contract, though CLI V3.5 had one rough edge: `PostFileSave` / `PostToolUse` hook stdout did not surface back to the agent during CLI tests even though the hooks executed ([roadmap.md Pending #4](https://github.com/bilalabic/notebook-necromancer/blob/main/docs/roadmap.md#pending)).

---

## 8. Lessons and limits

Every sharp edge below appeared during the build and drove a concrete engineering change:

1. **Windows headless runs cannot use shell auto-approve.** `kirocrew run` and cron-started Task Runner runs decline shell tools on Windows ([night-shift.md](night-shift.md#53-approvals-in-a-headless-night-run)). *Workaround:* Start Task Runner runs from the dashboard with `necro-builder`, let Crew execute `scripts/verify.py` as `taskrunner.test_command`, and later shift to dashboard-driven step-level sub-agents.
2. **`taskrunner.test_command` is global, and on Windows a missing script is `FAILED`, not `skipped`.** Setting `scripts/verify.py` globally caused any Task Runner run outside `notebook-necromancer` to burn retries ([night-shift.md](night-shift.md#51-setup)). *Workaround:* Clear `taskrunner.test_command` before switching projects.
3. **Built-in Task Runner review runs on the builder's own agent and sees only the first 8,000 characters of a diff.** It cannot enforce a separate read-only Opus reviewer gate ([night-shift.md](night-shift.md#52-how-a-step-runs-and-what-each-roadmap-claim-maps-to)). *Workaround:* Add an explicit `necro-reviewer` (`Opus 5.5`, read-only) landing gate on the full plan diff before squash-merging any PR.
4. **Over-aggressive hooks hurt velocity more than they help.** Our first hook set had four hooks (`necro-guard`, `necro-push-gate`, `necro-lint`, `necro-stop`). Dynamic command-name heuristics produced false denials on normal PowerShell syntax, `necro-lint` added up to 23 seconds of latency, and removing a hook script before restarting the gateway caused stale in-memory entries to fail closed on every call ([night-shift.md](night-shift.md#83-risks)). *Fix:* Commit `9c5549b` consolidated enforcement into `necro-guard` (`.env` files + force pushes only), commit `301d2c6` exempted `.env.*.example` templates, and `install_crew.py` prunes retired `necro-*` entries cleanly on reinstall.
5. **Sub-agents start outside the repo root, breaking relative `git` rules.** Because Crew sub-agents start in scratch directories and invoke `git -C <repo>`, `necro-reviewer`'s `git diff *` allow rule rejected legitimate reads. *Fix:* Commit `8d5e866` taught `sync_crew.py` to emit exact literal `git -C <repo>` twins (never `git -C *`, which would allow argument smuggling).
6. **Memory pressure and credit discipline.** Running 8 parallel builders plus Docker Postgres tests on a 32 GB Windows laptop briefly hit Crew's 2.0 GB free-memory critical alert, mitigated by capping concurrent database verification slots to 5 via file locks and letting Crew's spawn gate pause new builders. When the 8,000 Kiro credits ran out on December 3, development continued directly from the Kiro specs and `dag.json` checkpoint.

---

## 9. Other tools and third-party skills

The single disclosure record for all non-Kiro tools and development phases lives in [notebook-necromancer/docs/disclosure.md](https://github.com/bilalabic/notebook-necromancer/blob/main/docs/disclosure.md).

All eight vendored third-party skills under `skills/` keep their upstream licenses and `UPSTREAM.md` provenance records; see [README.md#credits](../README.md#credits) for pinned commits, licenses, and omitted scripts.
