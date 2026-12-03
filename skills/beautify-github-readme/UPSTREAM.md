# Upstream: beautify-github-readme

| Item | Value |
| --- | --- |
| Source repository | https://github.com/oil-oil/beautify-github-readme |
| Path | `skills/beautify-github-readme` |
| Commit | `44492582b4ef6ce050c285bd58bef64a20a67945` (2026-12-03) |
| License | MIT, "Copyright (c) 2026 oil-oil". The repository's root `LICENSE` is copied unchanged into this folder. |

## Changes

| File | Change |
| --- | --- |
| `SKILL.md` | Frontmatter only. Kept `name` and `description` unchanged. Added `always`, `triggers`, `license`, `upstream` and `modified`. Upstream has no other keys. The body is byte-identical to upstream. |
| `LICENSE` | Added: a copy of the repository's root `LICENSE`. |
| everything else | Unchanged: `agents/openai.yaml`, `references/*.md`, `scripts/*.py`. |

Nothing was left out.

## Scripts, and what they reach

Nothing runs on install or by itself. The scripts run only when the agent calls them, as
`SKILL.md` tells it to, and Kiro Crew's normal tool approval applies to each call.

| Script | Reaches |
| --- | --- |
| `scripts/audit_readme.py` | Local files only (Python standard library). Checks a README's local image references and basic SVG rules. |
| `scripts/render_motion_gif.py` | Local files, Pillow, and the `ffmpeg` and `rsvg-convert` (or macOS `sips`) programs already on `PATH`. It downloads nothing; it stops with a message when one of them is missing. |

## Notes for this project

- `agents/openai.yaml` is display metadata for another harness. Kiro Crew does not read it.
- The skill says GitHub does not play animation inside an SVG and recommends a GIF with a
  static SVG fallback. A user who asks for an animated SVG overrides that default; preview the
  SVG through an `<img>` tag before relying on its motion.
- Its optional "README MADE WITH" signature and `SHOWCASE.md` pull request are offers the
  skill makes after the owner approves the result. They are not needed to use it.
