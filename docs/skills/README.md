# Skills used

## Used: `design-taste-frontend` ("taste-skill")
- **File**: [taste-skill/SKILL.md](taste-skill/SKILL.md) — verbatim copy (≈88 KB) of the MIT-licensed skill by Leonxlnx (upstream: the `taste-skill` repository; licence text in [taste-skill/LICENSE](taste-skill/LICENSE)). It was found in one of the owner's local projects and is identical to the upstream `skills/taste-skill/SKILL.md`.
- **When**: 2026-12-01, for the UI redesign (sidebar layout, tokens, states).
- **How it was used — and limited**: the skill says it is for *landing pages, portfolios and redesigns, not dashboards or multi-step product UI*. The agent therefore applied **only its general rules**, not hero/bento/marketing rules:
  - a single accent colour (cobalt), neutral zinc base, no purple glow;
  - one radius scale and consistent control/button contrast;
  - designed loading, empty and error states;
  - real SVG icons instead of emoji;
  - dark mode following the system setting.
  Those rules are now written into [../design.md](../design.md) §9 and `static/style.css` tokens, so **you don't need to load the skill again** for ordinary UI work. Load it only for a redesign, and keep to the same subset.
- **How to use it with Claude Code**: copy `taste-skill/` to `.claude/skills/design-taste-frontend/` (or `~/.claude/skills/`) so it is discoverable; it is deliberately *not* installed project-wide because most changes here are small product-UI edits.

## Not part of this tool
- The owner's Android repository carried its own agent skills (a CodeQL-ticket workflow and a "new change" specification). They explain *why* the tool was needed, but they belong to that repository and are not copied here.
- No skill drove the engineering method; the method is described in [../engineering-method.md](../engineering-method.md). If you want it as a reusable skill, the natural candidate is "verify a CodeQL fix with codeql-validator" (steps: register repo → Detect → scan quick languages or the Java build → filter the rule → read the verdict).

## Suggested project skills (not created — only if the owner asks)
| Name | Purpose | Source of truth |
|---|---|---|
| `codeql-validator-change` | Runs the "How to make a change" loop in AGENTS.md | AGENTS.md, engineering-method.md |
| `codeql-validator-release` | Bump VERSION, build DMG/EXE, run built artifact on a temp data dir | engineering-method.md §B5 |
