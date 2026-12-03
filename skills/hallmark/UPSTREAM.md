# Upstream: hallmark

| Item | Value |
| --- | --- |
| Source repository | https://github.com/Nutlope/hallmark |
| Path | `skills/hallmark` |
| Commit | `04977e15f3dfd6ee4b74c887dac3eb52665d6c92` (2026-11-11) |
| License | MIT, "Copyright (c) 2026 Hallmark contributors". `LICENSE` ships inside the skill folder and is copied unchanged. |

## Changes

| File | Change |
| --- | --- |
| `SKILL.md` | Frontmatter only. Kept `name` and `description` unchanged. Added `always`, `triggers`, `license`, `upstream` and `modified`. Removed three keys Kiro Crew does not read: `argument-hint: "<prompt> \| redesign <path> \| audit <path>"`, `version: 2.0.0`, and `metadata` (`opencode/slash: "true"`). The body is byte-identical to upstream. |
| everything else | Unchanged, except the three files below. |

## Left out

| File | Why |
| --- | --- |
| `scripts/install-hook.mjs` | Writes a PostToolUse hook into Claude Code's `settings.json`. |
| `scripts/lint-hook.mjs` | The hook that installer wires up. |
| `scripts/install.mjs` | Copies the skill into other harnesses' folders (`~/.claude`, `~/.codex`, ...). |

The skill names `install-hook.mjs` only as a Claude Code option (`references/flow.md`); its
sweep, step 7, still runs `sloplint.mjs` by hand.

## Scripts that stay, and what they reach

Nothing runs on install or by itself. The scripts below run only when the agent calls them, as
`SKILL.md` tells it to, and Kiro Crew's normal tool approval applies to each call.

| Script | Reaches |
| --- | --- |
| `sloplint.mjs`, `refcheck.mjs` | Local files only. |
| `sloplint-render.mjs`, `capture.mjs`, `picture.mjs` | A local Chrome through Puppeteer, if Puppeteer is installed. They look up the global npm folder with `npm root -g`. |
| `theme.mjs` | Local files; its `photos` command downloads library photos from `upload.wikimedia.org` only. |
| `imagegen.mjs` | Together AI's image API, only when `TOGETHER_API_KEY` is set; that is a paid API. Without the key it falls back to placeholders. |
