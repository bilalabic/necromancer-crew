# Upstream: web-design-guidelines

| Item | Value |
| --- | --- |
| Source repository | https://github.com/vercel-labs/agent-skills |
| Path | `skills/web-design-guidelines` |
| Commit | `5a37a6329fbad3666c3207392a6a7c0110e92efb` (2026-11-20) |
| License of `SKILL.md` | MIT, declared in the repository README ("License: MIT"). The repository ships no LICENSE file and GitHub detects no license for it. |
| `references/command.md` | A snapshot of `command.md` from https://github.com/vercel-labs/web-interface-guidelines at commit `434b7f91364665f2f733b310ec54809bf8f37937`, SHA-256 `d246b026f4f29b5823a9cc857f9edf3d2507002e055e32040cadeaf3b38e0234` (checked). That repository's MIT license is copied unchanged to `LICENSE` in this folder. |

## Files

| File | Change |
| --- | --- |
| `SKILL.md` | Frontmatter only. Added `always`, `triggers`, `license`, `upstream` and `modified`. Removed the `metadata` block, which Kiro Crew does not read: `author: vercel`, `version: "1.1.0"`, `argument-hint: <file-or-pattern>`. `name` and `description` are unchanged. The body is byte-identical to upstream. |
| `references/command.md` | Unchanged. |
| `LICENSE` | Copied unchanged from vercel-labs/web-interface-guidelines at `434b7f91364665f2f733b310ec54809bf8f37937`. |

The skill has no scripts, hooks or other executable files. Its "Updating the Guidelines"
section lists `gh` and `curl` commands for a maintainer to run by hand; nothing runs on its own,
and the body tells the agent not to fetch rules from the network.
