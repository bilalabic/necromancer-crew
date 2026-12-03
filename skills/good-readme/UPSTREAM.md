# Upstream: good-readme

| Item | Value |
| --- | --- |
| Source repository | https://github.com/adewale/good-readme |
| Path | `skills/good-readme` |
| Commit | `17c42e29537ab9316339b73d57cbc74316cf01bd` (2026-11-05) |
| License | MIT, "Copyright (c) 2026 Ade". The repository's root `LICENSE` is copied unchanged into this folder. |

## Changes

| File | Change |
| --- | --- |
| `SKILL.md` | Frontmatter only. Kept `name` and `description` unchanged. Added `always`, `triggers`, `license`, `upstream` and `modified`. Replaced `license: MIT` with `license: MIT, see LICENSE`. Removed three keys Kiro Crew does not read: `compatibility` (a list of other agent clients), `references` (the four reference files, which the body links anyway) and `metadata` (`author: adewale`, `version: "0.1.1"`). The body is byte-identical to upstream. |
| `LICENSE` | Added: a copy of the repository's root `LICENSE`. |
| `references/*.md` | Unchanged. |

Nothing was left out. The skill has no scripts or hooks.

`references/cloudflare.md` applies only to projects that deploy on Cloudflare.
