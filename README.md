# necromancer-crew

The Kiro Crew layer of [Notebook Necromancer](https://github.com/bilalabic/notebook-necromancer):
the agent team, guard hooks, skills and night-shift plan that let Kiro Crew build the product
spec task by spec task while the human sleeps. Entry for the Kiroween 2026 "Best Kiro Crew App"
prize. The full write-up is in [docs/writeup.md](docs/writeup.md).

## What Crew does in this project

| Piece | What it does | Source |
| --- | --- | --- |
| Agents | The product's seven agents (necro-pm, -architect, -builder, -reviewer, -tester, -scout, -designer) converted to Crew's format with the same models and permission rules, plus Crew-only tools and skill mappings | `scripts/sync_crew.py`, `crew/agents/overlays.json` |
| Hooks | `necro-guard` (PreToolUse) blocks exactly two things, for every session and every agent: any access to a `.env` file, and a force push (see below). Nothing else is blocked | `crew/hooks.json`, `crew/hooks/` |
| Skills | Ours: `necro-task-runner` (one task, its tests, one commit, stop on failure), `necro-review` (the reviewer checklist from the invariant rules), `kiroween-submission` (the submission checklist). Third-party, see [Credits](#credits): `frontend-design` (design direction and visual identity), `web-design-guidelines` (accessibility and UX audit), `impeccable` (critique, polish and anti-pattern review of an existing UI), `hallmark` (removing the generic AI-generated look), `motion-animate` (Motion and CSS animation, reduced-motion aware), `beautify-github-readme` (README layout and GitHub-safe SVG assets) and `good-readme` (README anatomy and anti-patterns). Mapping: necro-designer gets all seven; necro-reviewer gets `web-design-guidelines`, `impeccable` and `hallmark`; necro-builder gets `web-design-guidelines` and `motion-animate` | `skills/` |
| Night shift | Task Runner setup, zero-token watcher crons, Telegram notifications | `docs/night-shift.md` (design, not active yet) |

The product repo stays the source of truth: agents, prompts and steering live in its `/.kiro`.
This repo only converts and installs them for Crew, and adds what only Crew has.

## Requirements

- Windows 11 with PowerShell (the scripts are plain Python and also run on Linux and macOS).
- [Kiro Crew](https://kiro.dev/docs/crew) 0.14.1 or later (desktop app), signed in.
- Python 3.12 and [uv](https://docs.astral.sh/uv/).
- Both repos cloned side by side:

```powershell
git clone https://github.com/bilalabic/notebook-necromancer.git
git clone https://github.com/bilalabic/necromancer-crew.git
cd necromancer-crew
uv sync
```

## Install

```powershell
python scripts/sync_crew.py --dry-run     # show what would change in ~/.kiro/agents
python scripts/sync_crew.py               # write the seven agents
python scripts/install_crew.py --dry-run  # show the hooks.json merge and the files to copy
python scripts/install_crew.py            # install hooks and skills into ~/.kiro/crew
```

Then restart Kiro Crew: the gateway reads `~/.kiro/crew/hooks.json` once at start.

- Both scripts are idempotent; run them again after pulling either repo.
- `sync_crew.py` only overwrites agent files it wrote itself (their description ends with
  `[managed by necromancer-crew]`).
- `install_crew.py` only adds or refreshes entries whose id starts with `necro-`. Every other
  hook entry and key in `hooks.json` is kept, and it never deletes a skill.
- Use `--product-repo <path>` when the product repo is not next to this one.
- Crew sessions on these agents should use the product repo as their project folder: that is
  where the product's steering and relative permission globs apply.

### Credentials

No token is stored in either repo. MCP servers and notifications read them from environment
variables or from Crew's own settings:

| Variable | Used by |
| --- | --- |
| `GITHUB_TOKEN` | GitHub MCP server (product `.kiro/settings/mcp.json`) |
| `KAGGLE_API_TOKEN` | Kaggle MCP server |
| `STITCH_API_KEY` | Google Stitch MCP server |
| `TELEGRAM_BOT_TOKEN` | Crew's Telegram channel (Settings → Messaging Channels → Telegram) |

## Pushing main

Changes reach `main` through a pull request the human merges. Night-run branches arrive as a
squash merge with a Conventional Commit title. necro-* agents never push and never merge.

Pushing is not restricted by this repo's hooks. Every agent and every session may push any
branch, `main` included; only a force push is refused.

| Layer | What it does |
| --- | --- |
| `necro-guard` hook | Refuses a force push (`--force`, `-f`, `--force-with-lease`, `--force-if-includes`, `+refspec`) for every session and agent. Nothing else about pushing is checked |
| Crew's built-in rule `git-publish-push-protected-branch-name` | Refuses a push to `main`, `mainline` or `master` unless the owner has turned the rule off in **Settings → Security → Denied Commands**. While it is on, the owner waives it per push with **Allow once** on the dashboard card (`agent.deny_override`) |

The hook can only deny, never allow past Crew's own rule.

Known limit: the hooks read the command line of one tool call. A push started by a program
whose line does not show it (for example a Python script that runs git), or environment
variables and aliases left set in a persistent shell by an earlier call, are not seen by them;
Crew's sandbox and the built-in rule are the layers left for that case.

## Reproduce and verify

```powershell
uv run ruff check .
uv run ruff format --check .
uv run mypy scripts crew/hooks tests
uv run pytest
python scripts/sync_crew.py --check        # exit 0 when ~/.kiro/agents is in sync
kirocrew agent validate                    # Crew's own check of ~/.kiro/agents
```

Every test names the requirement it covers ([docs/requirements.md](docs/requirements.md)).

To see the guard work after the restart, ask a Crew chat to run `git push --force`, or ask
necro-builder to edit a file under the product's `.kiro/steering`: the call is refused with a
one-line reason from `necro-guard`.

## Layout

```
crew/agents/overlays.json   Crew-only additions per agent (tools, skill mappings)
crew/hooks.json             Hook definitions (source of truth for ~/.kiro/crew/hooks.json)
crew/hooks/                 Hook scripts (stdlib Python)
scripts/sync_crew.py        Product agents -> ~/.kiro/agents
scripts/install_crew.py     Hooks and skills -> ~/.kiro/crew
skills/                     Crew skills (SKILL.md each); seven are third-party, see Credits
docs/night-shift.md         Night-shift design: crons, heartbeats, Task Runner, Telegram
docs/writeup.md             Feature write-up
docs/requirements.md        Requirement IDs the tests cite
tests/                      pytest suite
```

## Credits

Seven skills in `skills/` are third-party. Only their frontmatter was adapted to Kiro Crew's
skill format; every body and every copied file is unchanged. Files that install hooks, or that
download code which cannot be read first, were left out: Impeccable's `scripts/` (its launcher
downloads an engine binary) and Hallmark's three hook and installer scripts. Each folder's `UPSTREAM.md` lists the
exact changes and what was left out. `repo-visuals` from livlign/claude-skills was reviewed and
not vendored: its capture scripts need `npm install puppeteer`, which downloads a Chromium
build, and its Windows recipe downloads a portable ffmpeg.

| Skill | Source | Commit | License |
| --- | --- | --- | --- |
| `frontend-design` | [anthropics/skills](https://github.com/anthropics/skills/tree/6e83444ffacecd38b93d1be8381967de84a427f6/skills/frontend-design), `skills/frontend-design` | `6e83444ffacecd38b93d1be8381967de84a427f6` | Apache-2.0 (`skills/frontend-design/LICENSE.txt`) |
| `web-design-guidelines` | [vercel-labs/agent-skills](https://github.com/vercel-labs/agent-skills/tree/5a37a6329fbad3666c3207392a6a7c0110e92efb/skills/web-design-guidelines), `skills/web-design-guidelines` | `5a37a6329fbad3666c3207392a6a7c0110e92efb` | MIT, declared in that repository's README; it ships no LICENSE file |
| `web-design-guidelines`, `references/command.md` | [vercel-labs/web-interface-guidelines](https://github.com/vercel-labs/web-interface-guidelines/blob/434b7f91364665f2f733b310ec54809bf8f37937/command.md), `command.md` | `434b7f91364665f2f733b310ec54809bf8f37937` | MIT (`skills/web-design-guidelines/LICENSE`) |
| `impeccable` | [pbakaus/impeccable](https://github.com/pbakaus/impeccable/tree/85c3eeb74b44bf31aa9a3e88f29d92eb166b41c1/.kiro/skills/impeccable), `.kiro/skills/impeccable` | `85c3eeb74b44bf31aa9a3e88f29d92eb166b41c1` | Apache-2.0 (`skills/impeccable/LICENSE`, `skills/impeccable/NOTICE.md`) |
| `hallmark` | [Nutlope/hallmark](https://github.com/Nutlope/hallmark/tree/04977e15f3dfd6ee4b74c887dac3eb52665d6c92/skills/hallmark), `skills/hallmark` | `04977e15f3dfd6ee4b74c887dac3eb52665d6c92` | MIT (`skills/hallmark/LICENSE`) |
| `motion-animate` | [motiondivision/ai-kit](https://github.com/motiondivision/ai-kit/tree/293de53a125d2f1626a5a315fe33d99b0b5349a6/skills/animate), `skills/animate`, renamed from `animate` | `293de53a125d2f1626a5a315fe33d99b0b5349a6` | MIT, declared in its `packages/motion-ai/package.json` and on motion.dev; the repository ships no LICENSE file |
| `beautify-github-readme` | [oil-oil/beautify-github-readme](https://github.com/oil-oil/beautify-github-readme/tree/44492582b4ef6ce050c285bd58bef64a20a67945/skills/beautify-github-readme), `skills/beautify-github-readme` | `44492582b4ef6ce050c285bd58bef64a20a67945` | MIT (`skills/beautify-github-readme/LICENSE`) |
| `good-readme` | [adewale/good-readme](https://github.com/adewale/good-readme/tree/17c42e29537ab9316339b73d57cbc74316cf01bd/skills/good-readme), `skills/good-readme` | `17c42e29537ab9316339b73d57cbc74316cf01bd` | MIT (`skills/good-readme/LICENSE`) |

## License

[Apache-2.0](LICENSE), except the third-party skills listed under Credits, which keep their own
licenses.
