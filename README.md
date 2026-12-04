<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="docs/assets/banner-static.svg">
    <img src="docs/assets/banner.svg" width="100%" alt="necromancer-crew. One pen line on graph paper with six task ticks; each task beats green once its tests pass and it is committed.">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/bilalabic/necromancer-crew/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/bilalabic/necromancer-crew/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-4a4033?labelColor=1e1913"></a>
  <a href="https://notebook-necromancer.vercel.app"><img alt="Live Panel: notebook-necromancer.vercel.app" src="https://img.shields.io/badge/Live%20Panel-notebook--necromancer.vercel.app-86cdb4?labelColor=1e1913"></a>
  <a href="https://github.com/bilalabic/notebook-necromancer"><img alt="Product Repo: notebook-necromancer" src="https://img.shields.io/badge/Product%20Repo-notebook--necromancer-cfa85f?labelColor=1e1913"></a>
  <a href="docs/writeup.md"><img alt="Kiroween 2026: Best Kiro Crew App entry" src="https://img.shields.io/badge/Kiroween%202026-Best%20Kiro%20Crew%20App%20entry-4a4033?labelColor=1e1913"></a>
</p>

**`necromancer-crew` is the Kiro Crew automation, safety-hook, and skill layer that built [Notebook Necromancer](https://github.com/bilalabic/notebook-necromancer)** ([live panel](https://notebook-necromancer.vercel.app)). The product repository remains the single source of truth for `.kiro/agents/`, `.kiro/specs/`, and `.kiro/steering/`; this repository converts those 7 agents into Kiro Crew format, enforces a fail-closed `PreToolUse` safety hook (`necro-guard`), packages 11 role-mapped skills, and documents the night-shift and step-level DAG orchestration that landed all 10 feature plans (274/274 steps).

See [docs/writeup.md](docs/writeup.md) for the full Kiroween 2026 **Best Kiro Crew App** write-up with measured logs, blocked calls, surface comparison, and engineering lessons.

## What it delivered

| Capability | Verified result | Details |
| --- | --- | --- |
| **Synced custom agents** | **7** V3 agents (`pm`, `architect`, `builder`, `reviewer`, `tester`, `scout`, `designer`) with deterministic `git -C <repo>` twins | [docs/writeup.md §2–§3](docs/writeup.md#2-what-crew-does-in-this-project) |
| **Fail-closed safety hook** | `necro-guard` (`PreToolUse`) screened **10,471** tool calls; covered by **318** pytest tests in this repo | [Hooks](#hooks), [docs/requirements.md](docs/requirements.md) |
| **Parallel spec delivery** | **4** Task Runner plans (`118` completed steps, PRs #5–#8) + 8-worktree step-level DAG orchestration (**274/274** steps, **10/10** plans landed) | [docs/night-shift.md §8](docs/night-shift.md#8-current-setup-and-risks) |
| **Role-mapped skills** | **11** skills (`3` original workflow/review/submission + `8` pinned third-party UI, README, and diagram skills) | [Skills and agents](#skills-and-agents) |
| **Live ops** | Telegram 15-minute progress digests, PR/E2E alerts, and host-memory pressure warnings | [docs/night-shift.md §6](docs/night-shift.md#6-telegram-notifications) |

## How it works

![Orchestration: a tasks.yaml plan feeds the Task Runner, which starts up to three runs, each in its own git worktree. After every step the tests run, a fresh session reviews the diff and one commit is made. necro-reviewer reads each finished branch, then the owner squash-merges a pull request into main. The necro-guard hook covers every step.](docs/assets/orchestration.svg)

1. **Plan.** Each of the 10 product specs has a `tasks*.yaml` plan (`.kiro/specs/<spec>/tasks*.yaml`, 12 files total): one step per task with explicit dependencies and file ownership.
2. **Execute (Task Runner → Step-level DAG).** The first four plans (`worker-foundation`, `resolver`, `code-pulse`, `necromancer-mcp` part 1) ran via Crew's Task Runner on isolated `kirocrew/task/*` branches (PRs #5–#8). On December 3, execution switched to step-level DAG orchestration ([docs/night-shift.md §8.2](docs/night-shift.md#82-step-level-orchestration)), dispatching up to 8 concurrent `necro-builder` sub-agents in isolated worktrees.
3. **Verify every step.** Each step runs `scripts/verify.py` (with isolated reset Postgres databases during parallel runs) before making a Conventional Commit.
4. **Reviewer gate.** `necro-reviewer` (read-only, `Opus 5.5`) reviews each finished plan diff against `.kiro/steering/necro-rules.md` before merge.
5. **Land on `main`.** `necro-*` agents never push or merge; each finished plan lands as one squash-merged PR on `main` while `archive/*` branches keep every per-step commit.

[docs/night-shift.md](docs/night-shift.md) documents the settings, limits, and operational risks behind both phases.

## Install

You need Windows 11 with PowerShell, [Kiro Crew](https://kiro.dev/docs/crew) 0.14.1 or later (desktop app, signed in), Git, Python 3.12 and [uv](https://docs.astral.sh/uv/). Clone both repos side by side:

```powershell
git clone https://github.com/bilalabic/notebook-necromancer.git
git clone https://github.com/bilalabic/necromancer-crew.git
cd necromancer-crew
uv sync
python scripts/sync_crew.py --dry-run     # show what would change in ~/.kiro/agents
python scripts/sync_crew.py               # write the seven agents
python scripts/install_crew.py --dry-run  # show the hooks.json merge and the files to copy
python scripts/install_crew.py            # install hooks and skills into ~/.kiro/crew
```

Then restart Kiro Crew: the gateway reads `~/.kiro/crew/hooks.json` once, at start. On Linux and macOS the commands are the same. The scripts are plain Python with POSIX code paths, but this repo was developed on Windows 11.

- Both scripts are idempotent. Run them again after pulling either repo.
- Use `--product-repo <path>` when the product repo is not next to this one.
- `sync_crew.py` writes `~/.kiro/agents/<name>.json`. It only overwrites files it wrote itself, marked by a description that ends with `[managed by necromancer-crew]`, and it does not delete agents removed from the product repo.
- `install_crew.py` copies the hook scripts to `~/.kiro/crew/necromancer/hooks` and each skill folder to `~/.kiro/crew/skills`, after running the hook against sample calls. Hook entries whose id starts with `necro-` are added or refreshed, and any `necro-` entry that `crew/hooks.json` no longer lists is removed, so a retired hook does not stay live. Every other entry and key in `hooks.json` is kept. The first change saves `hooks.json.necro-backup`. A skill folder the script did not install is skipped, and no skill is ever deleted.
- Run Crew sessions on these agents with the product repo as the project folder, so the product's steering and relative permission globs apply.

## Credentials

No token is stored in either repo. MCP servers and notifications read them from environment variables or from Crew's own settings:

| Variable | Used by |
| --- | --- |
| `GITHUB_TOKEN` | GitHub MCP server (product `.kiro/settings/mcp.json`) |
| `KAGGLE_API_TOKEN` | Kaggle MCP server |
| `STITCH_API_KEY` | Google Stitch MCP server |
| `TELEGRAM_BOT_TOKEN` | Crew's Telegram channel (Settings, Messaging Channels, Telegram) |

## Hooks

`necro-guard` is the only hook installed ([crew/hooks.json](crew/hooks.json), scripts in [crew/hooks/](crew/hooks)). It runs before every tool call, for every session and every agent, and blocks exactly two things:

- **A real `.env` file**, read or written by a file tool, a shell command or interpreter code. Templates are allowed: a name whose last suffix is `example`, `sample` or `template`, such as `.env.example`.
- **A force push**: `--force`, `-f`, `--force-with-lease`, `--force-if-includes` or a `+refspec`.

A denied call gets a one-line reason. A crash, a bad payload or a missing config also denies the call (fail closed). To see it work after the restart, ask a Crew chat to run `git push --force` or to read `.env`.

Everything else is left alone, on purpose: ordinary pushes, merges, deletes and writes to the product's `.kiro/steering`, `.kiro/agents` and `.kiro/hooks`. Since an agent can now edit the rules it runs under, read those paths in the diff before you merge. `necro-builder` and `necro-tester` also deny `git push*` in their permission rules. A push to `main` is refused by Crew's own rule `git-publish-push-protected-branch-name`; the owner waives it per push with **Allow once** on the dashboard card, or turns it off under Settings, Security, Denied Commands. The hook can only deny, never allow past that rule.

The guard is friction against two accidents, not a sandbox. It reads one tool call's command line, so a push started by a program whose line does not show it, such as a Python script that runs git, is not seen.

## Skills and agents

Three skills are ours: `necro-task-runner` (one task, its tests, one commit; inside the Task Runner the runner owns git), `necro-review` (the reviewer checklist from the invariant rules) and `kiroween-submission` (the submission checklist). Eight are third-party, see [Credits](#credits): `frontend-design` (design direction), `web-design-guidelines` (accessibility and UX audit), `impeccable` (critique and polish of an existing UI), `hallmark` (removing the generic AI-generated look), `motion-animate` (animation, reduced-motion aware), `beautify-github-readme` and `good-readme` (README layout and anatomy), `diagram-design` (branded diagrams). The mapping lives in [crew/agents/overlays.json](crew/agents/overlays.json); `necro-pm` also gets Crew's messaging and cron tools. `necro-architect`, `necro-scout` and `necro-tester` get no skills.

| Agent | Our skills | Third-party skills |
| --- | --- | --- |
| `necro-designer` | none | `frontend-design`, `web-design-guidelines`, `impeccable`, `hallmark`, `motion-animate`, `beautify-github-readme`, `good-readme`, `diagram-design` |
| `necro-builder` | `necro-task-runner` | `web-design-guidelines`, `motion-animate` |
| `necro-reviewer` | `necro-review` | `web-design-guidelines`, `impeccable`, `hallmark` |
| `necro-pm` | `necro-task-runner`, `necro-review`, `kiroween-submission` | none |

## Verify

```powershell
uv run ruff check .
uv run ruff format --check .
uv run mypy scripts crew/hooks tests
uv run pytest
python scripts/sync_crew.py --check    # exit 0 when ~/.kiro/agents is in sync
kirocrew agent validate                # Crew's own check of ~/.kiro/agents
```

Every test names the requirement it covers ([docs/requirements.md](docs/requirements.md)).

## Credits

Eight skills in `skills/` are third-party. Only their frontmatter was adapted to Kiro Crew's skill format; every `SKILL.md` body is unchanged, and each folder's `UPSTREAM.md` lists the exact changes and what was left out. Files that install hooks, that file issues on their own, or that download code which cannot be read first were left out: Impeccable's `scripts/` (its launcher downloads an engine binary), Hallmark's three hook and installer scripts, and diagram-design's `scripts/report_issue.py`. `repo-visuals` from livlign/claude-skills was reviewed and not vendored: its capture scripts need `npm install puppeteer`, which downloads a Chromium build, and its Windows recipe downloads a portable ffmpeg.

| Skill | Source, pinned | Commit | License |
| --- | --- | --- | --- |
| `frontend-design` | [anthropics/skills](https://github.com/anthropics/skills/tree/6e83444ffacecd38b93d1be8381967de84a427f6/skills/frontend-design) | `6e83444` | Apache-2.0 |
| `web-design-guidelines` | [vercel-labs/agent-skills](https://github.com/vercel-labs/agent-skills/tree/5a37a6329fbad3666c3207392a6a7c0110e92efb/skills/web-design-guidelines) | `5a37a63` | MIT, declared in its README; no LICENSE file |
| `web-design-guidelines`, `references/command.md` | [vercel-labs/web-interface-guidelines](https://github.com/vercel-labs/web-interface-guidelines/blob/434b7f91364665f2f733b310ec54809bf8f37937/command.md) | `434b7f9` | MIT |
| `impeccable` | [pbakaus/impeccable](https://github.com/pbakaus/impeccable/tree/85c3eeb74b44bf31aa9a3e88f29d92eb166b41c1/.kiro/skills/impeccable) | `85c3eeb` | Apache-2.0, with a NOTICE file |
| `hallmark` | [Nutlope/hallmark](https://github.com/Nutlope/hallmark/tree/04977e15f3dfd6ee4b74c887dac3eb52665d6c92/skills/hallmark) | `04977e1` | MIT |
| `motion-animate` | [motiondivision/ai-kit](https://github.com/motiondivision/ai-kit/tree/293de53a125d2f1626a5a315fe33d99b0b5349a6/skills/animate), renamed from `animate` | `293de53` | MIT, declared in its `package.json` and on motion.dev; no LICENSE file |
| `beautify-github-readme` | [oil-oil/beautify-github-readme](https://github.com/oil-oil/beautify-github-readme/tree/44492582b4ef6ce050c285bd58bef64a20a67945/skills/beautify-github-readme) | `4449258` | MIT |
| `good-readme` | [adewale/good-readme](https://github.com/adewale/good-readme/tree/17c42e29537ab9316339b73d57cbc74316cf01bd/skills/good-readme) | `17c42e2` | MIT |
| `diagram-design` | [cathrynlavery/diagram-design](https://github.com/cathrynlavery/diagram-design/tree/8a6398c954b61fd98e0a7cfbd4f384ec10e1b7d6/skills/diagram-design) | `8a6398c` | MIT |

Each folder ships its own license file where upstream has one; see its `UPSTREAM.md`.

## License

[Apache-2.0](LICENSE), except the third-party skills listed under Credits, which keep their own licenses.
