# Upstream: impeccable

| Item | Value |
| --- | --- |
| Source repository | https://github.com/pbakaus/impeccable |
| Path | `.kiro/skills/impeccable` (the repository's own Kiro build of the skill) |
| Commit | `85c3eeb74b44bf31aa9a3e88f29d92eb166b41c1` (2026-12-03) |
| License | Apache-2.0. `LICENSE` and `NOTICE.md` are copied unchanged from the repository root. `NOTICE.md` records that `reference/ios.md` and `reference/android.md` derive from ehmo/platform-design-skills (MIT). |

## Changes

| File | Change |
| --- | --- |
| `SKILL.md` | Frontmatter only. Kept `name` and `description` unchanged. Added `always`, `triggers`, `upstream` and `modified`. Replaced `license: Apache 2.0` with `license: Apache-2.0, see LICENSE and NOTICE.md`. Removed `version: 4.13.1`, which Kiro Crew does not read. The body is byte-identical to upstream. |
| `reference/**` | Unchanged. |
| `LICENSE`, `NOTICE.md` | Added from the repository root, unchanged. |

## Left out: `scripts/`

Upstream ships a launcher, `scripts/impeccable` and `scripts/impeccable.cmd`. The skill's Setup
step tells the agent to run it once per session. The launcher runs an engine binary that ships
beside it or is downloaded once on first run (checked against `engine-checksums.txt`). That
binary cannot be read before it runs, so the whole `scripts/` folder (12 files) is left out:
the launcher, `engine-checksums.txt`, `VERSION`, `command-metadata.json`, the font index data and
the `live-browser*.js` and `modern-screenshot.umd.js` browser helpers.

What this costs: the launcher's commands do not run here. That covers loading project context
(`context`), screenshots (`shot`), the deterministic anti-pattern detector, `live` and
`generate` modes, `pin`, `doctor`, `foundations`, and the design-detector hook (`hooks`). The
skill handles a missing launcher itself ("Launcher unavailable" in `SKILL.md`): it reads
PRODUCT.md and DESIGN.md directly and goes on. Critique, audit and polish keep their reference
playbooks, `reference/critique-rubric.md` and `reference/craft-floor.md`.

To add the launcher later, copy `scripts/` from the same commit into this folder and rerun
`scripts/install_crew.py`.
