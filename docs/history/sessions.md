# Session chronology

What the owner asked for, in order, and what came of it. Owner wording is quoted (trimmed); company/ticket/repository names of the *scanned* project are replaced by "the Android repo" because they are not part of this tool.
Reconstructed on 2026-12-18 from the local Claude Code transcripts listed at the bottom. **Gaps**: the transcript of the first build ends mid-way through some turns (an API error at one point), and the working files of throw-away UI tests (puppeteer scripts, screenshots in `/tmp/cvshots`) were not kept.

## 2026-12-01 — Origin and first build (one long session, started in the Android repo's workspace)
Context: the owner was fixing ~30 high-severity CodeQL alerts in an Android repo and asked "have you used local CodeQL CLI to verify for each PR after the change?" — verifying every fix with a real CodeQL run was slow and ad hoc, which led to this tool.

| # | Owner request (quoted) | Outcome |
|---|---|---|
| 1 | "I want to build a client … config a local repository, and use build-in CodeQL CLI to do scanning and provide the scanning result (can be the same format with github website), user can filter the result by the rule (best to have the automatch dropdown list in UI) … Also need to find a way to trigger the update of CodeQL CLI" | First version: Python stdlib server + browser UI. Tested API end-to-end and a real scan; UI not seen in a browser yet (R1–R4) |
| 2 | (follow-up; request text not recovered) `restart.sh` built and tested, incl. stale/reused pid and foreign port | restart safety rules ([engineering-method.md](../engineering-method.md) A3) |
| 3 | "I want a client, and the required dependencies / db should be built-in. restart.sh should open a client instead of let user access the browser" | pywebview window; `.venv`, `data/cli` (APFS clone of Homebrew CodeQL 2.27.6), `data/codeql-cache`; `setup.sh` (D1, D2) |
| 4 | Pasted a failure: `ERROR in swift: swift needs a build command (not supported by this tool yet)` | Detect follows CI workflow languages; Swift/C# skipped with note (R1.1, R2.2) |
| 5 | "will this tool auto scan current local branch, and not change it to any other branch? in the report I want to see it was scanned in which branch." | Read-only git, branch/commit/dirty recorded, mid-scan change warning (R2.3) |
| 6 | (git worktree side-conversation about the Android repo — not about this tool) | none |
| 7 | (the agent deleted `data/config.json` and `data/scans` while cleaning up tests; reported and apologised) | `CODEQL_VALIDATOR_DATA`, tests on temp dirs, README note (R6) |
| 8 | "help me to summarize the prompt I told you, so that I can use the same to ask AI to build this tool again" | [original-request-and-rebuild-prompt.md](original-request-and-rebuild-prompt.md) |
| 9 | (UI redesign — the request itself is not in the recovered transcript; sidebar layout, **taste-skill** consulted) | Single-screen UI, one cobalt accent, drawer, dialogs, empty/error states; tested with headless Chrome (R/UI) |
| 10 | "help to build a dmg file which can be installed" | `build_dmg.sh`, `dist/CodeQL-Validator-1.0.0.dmg` (12 MB), ad-hoc signed, data in Application Support (D3) |
| 11 | "right to left drawer width can be more (80% of the left main panel), and I'm not able to see the scroll bar at the right border, it's hard for me to scroll the page" | Drawer 80 %, 14 px always-visible scrollbars, click-outside closes |
| 12 | "the left menu panel width can be changed by dragging it" | Draggable sidebar 180–480, remembered, double-click resets |
| 13 | "for the scanned issues, user should be able to copy the issue details for each and paste with the perfect format for AI to understand the issue and provide the fix" | **Copy for AI** (R3.5) |
| 14 | "severity filter should have a list of pills which can be used for selection, and support multiple selection" (with a screenshot) | Severity pills, multi-select (R3.3) |
| 15 | Pasted a *Copy for AI* output for a `java/sensitive-log` alert: "some change is required" | Used the tool itself to find that the first fix was incomplete; fixed and re-scanned with Java (0 alerts). Not a change to the tool, but the clearest proof of its purpose |

## 2026-12-03 — Maintenance (session "familiarize with this project first")
| Owner request | Outcome |
|---|---|
| "familiarize with this project first" | Read-through; summary of layout (README/app/server/static) |
| "user should be able to remove the added repository, and be able to remove the scanned result" | Trash buttons; `DELETE /api/scans`; 409 guards (R5, R3.4) |
| "when I click check for update, it shows checked, user doesn't know if there's any update or not" | Result toasts, button busy state, honest status text (R4.1) |
| "generate dmg" | Rebuilt `dist/CodeQL-Validator-1.0.0.dmg`; version left at 1.0.0 (B7) |

## 2026-12-18 — Windows port and archive
| Owner request | Outcome |
|---|---|
| "check whether codeql-validator supports Windows; if not, add support, and finally produce two scripts that can directly build the dmg and the exe" | Not supported before (killpg, symlink, `pbcopy`, `~/Library`, `codeql` literal, …). Ported; `build_exe.ps1` / `.bat` added next to `build_dmg.sh`; Windows run **unverified** (U1) |
| "archive this tool: requirements/design/change records, engineering method + skills used, README/intro; decide what belongs in Agent.md; goal: next time an AI agent can continue developing without any context from me" | This documentation set; `tests/` + `check.py` added so the described method is real; discovered that the original sessions used **no TDD/tests** and documented that honestly |

## Sources
Reconstructed from the owner's local Claude Code session transcripts (not part of this repository, and they contain data of unrelated projects): the 2026-12-01 build session (messages ≈ 780–1660 of a longer session held in another project's workspace), the 2026-12-03 maintenance session, and the 2026-12-18 sessions (Windows port, archive, improvements).
