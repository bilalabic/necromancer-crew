# Upstream: motion-animate

| Item | Value |
| --- | --- |
| Source repository | https://github.com/motiondivision/ai-kit (the Motion team's AI Kit) |
| Path | `skills/animate` |
| Commit | `293de53a125d2f1626a5a315fe33d99b0b5349a6` (2026-11-28) |
| License | MIT, declared by `packages/motion-ai/package.json` and by https://motion.dev/docs/ai-kit-install ("free and open source (MIT)"). The repository ships no LICENSE file and GitHub detects no license for it. |

## Changes

| File | Change |
| --- | --- |
| `SKILL.md` | Frontmatter only. Renamed `name: animate` to `name: motion-animate`, so it names its source and does not read as Impeccable's `animate` command. Kept `description` unchanged. Added `always`, `triggers`, `license`, `upstream` and `modified`. The body is byte-identical to upstream. |
| `css-or-motion.md`, `react.md`, `vue.md`, `motion.md`, `base-ui.md` | Unchanged. |

The skill has no scripts or hooks. `react.md`, `vue.md` and `motion.md` point to the Motion MCP
server's `docs` skill for the latest API docs. That server is not configured in Kiro Crew; the
best-practice rules here work without it.
