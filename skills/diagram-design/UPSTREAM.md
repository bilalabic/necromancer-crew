# Upstream: diagram-design

| Item | Value |
| --- | --- |
| Source repository | https://github.com/cathrynlavery/diagram-design |
| Path | `skills/diagram-design` |
| Commit | `8a6398c954b61fd98e0a7cfbd4f384ec10e1b7d6` (2026-12-01) |
| License | MIT, "Copyright (c) 2025 Cathryn Lavery". The repository's root `LICENSE` is copied unchanged into this folder. |

## Changes

| File | Change |
| --- | --- |
| `SKILL.md` | Frontmatter only. Kept `name` and `description` unchanged. Added `always`, `triggers`, `license`, `upstream` and `modified`. Replaced `license: MIT` with `license: MIT, see LICENSE`. Removed one key Kiro Crew does not read: `metadata` (`version: "2.6"`). The body is byte-identical to upstream. |
| `LICENSE` | Added: a copy of the repository's root `LICENSE`. |
| `THIRD_PARTY_LICENSES.md` | Added: a copy of the repository's root file of the same name. It lists the icon sets bundled in `references/primitive-icons.md` and `assets/icons.html` (Tabler Icons, MIT; Simple Icons, CC0; log-z/logos, MIT). |
| everything else | Unchanged, except that this repository's `.gitattributes` (`eol=lf`) stores the few upstream files that ship with CRLF line endings, such as some `assets/example-*.html` files, with LF. |

## Left out

| File | Reason |
| --- | --- |
| `scripts/report_issue.py` | It files GitHub issues through the `gh` CLI and submits on its own when `DIAGRAM_DESIGN_AUTO_REPORT=1` is set. Section 13 of `SKILL.md` describes it, so that section does not work here. |

Only files outside this skill folder were skipped otherwise: the upstream repository's plugin manifests, CI, tests and maintainer files are not part of the skill.

## What the scripts reach

| Script | Reaches |
| --- | --- |
| `drawio_extract.py`, `excalidraw_extract.py`, `mermaid_extract.py`, `plantuml_extract.py` | Local input files only. |
| `export_svg.py`, `self_check.py`, `verify_geometry.py` | Local files only. |
| `export_png.py`, `export_pdf.py` | A local HTML file through Playwright. They start Playwright's own bundled Chromium (`chromium.launch()`), which exists only after `playwright install`; nothing here runs that. Diagrams in this repository are rasterized with a short script that launches the installed Chrome (`channel="chrome"`) instead. |
| `mcp_server.py` | A local stdio server over the scripts above. Nothing registers it. |

The skill's brand onboarding (`references/onboarding.md`, option (a) "website URL") tells an agent to read an external site. That text is kept and was not run for this repository; the palette comes from the product's `DESIGN.md`.

The HTML files in `assets/` load Google Fonts when opened, as upstream ships them. Use the skill's `system` font source (`references/style-guide.md`, "Font source") to produce output that makes no network request.
