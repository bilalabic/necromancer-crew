# necromancer-crew: feature write-up (outline)

Entry for the Kiroween 2026 "Best Kiro Crew App" prize. Product: Notebook Necromancer
([bilalabic/notebook-necromancer](https://github.com/bilalabic/notebook-necromancer)).
Sections marked TODO are filled in as the build goes; every number comes from a log, a commit
or a Crew report, never from memory.

## 1. The problem Crew solves here

- One sentence on Notebook Necromancer (watch, repair in a sandbox, verify).
- Why the build needs a second pair of hands: deadline, nine specs, a night shift.
- TODO: the final scope in numbers (specs, tasks, commits).

## 2. What Crew does in this project

| Crew feature | What it does for Necromancer | Where it lives |
| --- | --- | --- |
| Custom agents | Seven product agents (pm, architect, builder, reviewer, tester, scout, designer) synced from the product repo | `scripts/sync_crew.py`, `crew/agents/overlays.json` |
| Hooks | `necro-guard` only, before every tool call for every session and agent: refuses a real `.env` file (templates such as `.env.example` are allowed) and a force push, and fails closed. Nothing else is blocked | `crew/hooks.json`, `crew/hooks/necro_guard.py`, `docs/night-shift.md` 8.1 |
| Skills | Three of ours (one-task runner, reviewer checklist, submission checklist) and eight vendored third-party skills for design, README and diagrams | `skills/`, `crew/agents/overlays.json` |
| Scheduling and heartbeats | Designed (night queue, CI, uptime and stall watchers) but not registered; the live loop is the orchestrator's 15-minute status | `docs/night-shift.md` |
| Task Runner | Built the first four plans (worker-foundation, resolver, code-pulse, necromancer-mcp part 1): one commit per step, a review session per step, landed as PRs #5 to #8 | `docs/night-shift.md` 5 |
| Step-level orchestration | Since 2026-12-03 15:33, the remaining plans: every step of ten plan files in one graph (251 steps), up to eight `necro-builder` sub-agents in their own worktrees, a verify gate per step, `necro-reviewer` per plan, one squash-merged PR per plan | `docs/night-shift.md` 8.2 |
| Notifications | Telegram: a status every 15 minutes, and one-line alerts on each landing, pull request, finished or blocked plan and review BLOCK | `docs/night-shift.md` 8.2 |
| MCP | The product's servers (GitHub, Playwright, Supabase, Kaggle, Stitch) | product `.kiro/settings/mcp.json` |

TODO: one short paragraph per row with a real example from the build.

### Commit history

- `main` holds one commit per plan: each plan lands as a single squash-merged commit with a
  Conventional Commit title.
- `archive/*` branches keep the step history: every step commit of a plan, unchanged.
- Nothing is force-pushed. In this repo each job lands as one commit.

## 3. Architecture

- Two repos: the product (`/.kiro` is the source of truth for agents and steering) and this
  repo (the Crew layer, installed with two scripts).
- Diagram: product `.kiro/agents` → `sync_crew.py` → `~/.kiro/agents`; `crew/` + `skills/` →
  `install_crew.py` → `~/.kiro/crew/`.
- Why the agents are copied, not linked: Crew on KAS reads only `~/.kiro/agents`.
- TODO: diagram image.

## 4. Safety model

- Invariant rules from the product (`necro-rules.md`) and how each layer enforces them:
  agent permission rules (relayed deny rules), Crew hooks (fail closed), the reviewer agent
  (read-only, Opus), the product's own verifier.
- What a hook can and cannot see (payload limits, restart needed after install).
- TODO: one blocked call from a real session, with the hook's message.

## 5. The night shift

- Schedule, heartbeats, concurrency limit, one commit per task, reviewer gate.
- TODO: first night's numbers: tasks attempted, done, failed, blocked, reviewer blocks,
  credits spent against the 8,000 budget.
- TODO: a Telegram screenshot.

## 6. Install and reproduce

Short version of the README steps; link to the README for details.

## 7. Kiro surfaces compared

- Kiro IDE: specs, steering, IDE hooks. Kiro Crew: execution, schedules, memory, channels.
  Kiro CLI: the engine behind Crew.
- TODO: what worked better in which surface, with one example each.

## 8. Lessons and limits

- TODO: what broke, what we changed, what Crew could not do (with the workaround).

## 9. Other tools

Drawn from the product's `docs/disclosure.md`, the single disclosure record.
