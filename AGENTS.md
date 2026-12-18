# AGENTS.md — CodeQL Validator

Read this first. It is written so that an AI agent can pick up a new feature or bug fix **without asking the owner for context**.
Everything deeper lives in [docs/](docs/README.md); the table at the end says which file to open for what.

## What this is
A desktop client (native window, no browser tab) around the CodeQL CLI. A developer registers a local repository, runs the same
CodeQL scan as CI, and filters the result by rule to confirm that the alert they fixed is gone **before delivering the change**.
Runs on macOS (DMG) and Windows 10/11 (installer exe). Python backend + vanilla-JS single page UI in a pywebview window.

## Commands
| Task | macOS / Linux | Windows |
|---|---|---|
| Check a change (compile + `node --check` + unit/API tests + headless-Chrome UI smoke test) | `python3 check.py` | `python check.py` |
| Only the tests | `python3 -m unittest discover -s tests -t . -v` | same |
| Run the app (foreground / restart in background) | `./run.sh` / `./restart.sh [--port N]` | `.venv-win\Scripts\python app.py` |
| CLI maintenance without a window | `./run.sh --update` · `./run.sh --bootstrap system\|download` | `python server.py --update` |
| Build the installer | `./build_dmg.sh` → `dist/CodeQL-Validator-<ver>.dmg` | `build_exe.bat` → `dist\CodeQL-Validator-<ver>-setup.exe` + `-portable.zip` |

## Repository map
```
server.py        ALL backend logic, stdlib only (~1000 lines): config, CodeQL CLI discovery/update, jobs, repo detect, scan, SARIF -> results, "copy for AI" text, HTTP handler + route()
app.py           pywebview window; JS bridge (copy_text, pick_folder); login-env import (mac); clipboard (win32/pbcopy)
static/           index.html, app.js (state S, data, repoId; polls /api/job), style.css (design tokens at top)
tests/            unittest suite (`test_server.py` unit+API, `test_scan_pipeline.py` runs `run_scan` against `fake_codeql.py`, `test_cli_management.py` covers download/install offline, `test_app.py` the window glue, `test_ui_smoke.py` + `test_ui_interactive.py` (+ `cdp.py`) drive a headless Chrome/Edge; UI tests auto-skip without a browser — see docs/engineering-method.md §B2b); redirects data dirs to a temp folder BEFORE importing server
check.py          one-command gate used before every handoff (also what CI runs)
.github/workflows/ci.yml   check on macOS+Windows, builds both installers, smoke-runs the Windows exe (never run yet: no remote)
build_dmg.sh / build_exe.ps1 / build_exe.bat   packaging (PyInstaller; DMG via hdiutil; EXE installer via Inno Setup + portable zip)
setup.sh run.sh restart.sh   POSIX dev launchers (no Windows equivalent by design)
data/            USER'S REAL DATA in dev mode (config.json, scans/, cli/, codeql-cache/). git-ignored
VERSION          single source of the version string used by both build scripts
docs/            requirements, design, engineering method, backlog, history, skills (see index below)
```

## Hard rules (each one exists because something went wrong or is security-critical)
1. **Never delete, overwrite or "clean up" `data/`.** It holds the owner's registered repositories and scan history. A test run once wiped it (2026-12-01).
   Tests and experiments must set `CODEQL_VALIDATOR_HOME` **and** `CODEQL_VALIDATOR_DATA` to a temp dir *before* importing `server` (see `tests/test_server.py`).
2. **Never switch, checkout, stash or modify the branch/working tree of a scanned repository.** Only read-only git commands (`rev-parse`, `status`, `log`). Every scan records branch, commit, dirty files.
3. **Keep the server stdlib-only** and bound to `127.0.0.1`. Every `/api/` call needs the per-run `X-Token`; `Host`/`Origin` must be loopback; `read_snippet` must reject paths outside the repo.
   The repo's build command is executed by a scan, so these checks are the only barrier — never weaken them, and add a test for any new endpoint that reads files or runs commands.
4. **Verdict stays tri-state** in the UI: green = rule evaluated with 0 alerts (fixed), red = N alerts remain, **yellow = rule did not run (not proof of a fix)**. Never turn "rule absent" into green.
5. **Cross-platform**: no new `os.killpg`, `start_new_session`, symlink, `pbcopy`, `/bin/sh`, `~/Library` or `"codeql"` literals outside the existing helpers
   (`POPEN_FLAGS`, `kill_proc`, `set_current`, `app_data_dir`, `CODEQL_EXE`, `NOWIN`, `copy_windows`). Pass `encoding="utf-8"` to every text file read/write and subprocess. Use `pathlib`.
6. **Do not bundle the CodeQL CLI in installers** (license forbids redistribution). The app uses an installed CodeQL or downloads the official bundle.
7. **One job at a time** (`start_job`). Cancelling must kill the whole process tree. A repo/scan that a running job uses must not be deletable (HTTP 409).
8. **Databases are deleted after analysis; only SARIF is kept.** Scan DBs live under `data/scans/…`, never inside the user's repository.
9. **UI language is English**; follow the existing design tokens (one cobalt accent, neutral base, radii 8/12px, SVG icons not emoji, visible scrollbars, dark mode via `prefers-color-scheme`). See `docs/design.md` §9.
10. **Report honestly.** State what you ran and what you did not (real window, real Java build, real Windows machine). Do not claim "works" from a syntax check.

11. **A comparison only speaks about languages scanned in both scans** (`result_languages`); never label alerts new/fixed across a language that was missing, failed or skipped.
12. **Nothing identifying goes into committed files**: no customer/company/product names from scanned repositories, no real home paths, no secrets, no files from `data/ dist/ build/`. Use generic examples. `tests/test_repo_hygiene.py` enforces it; details in `docs/publishing.md`.

## How to make a change (test-first where the logic is testable)
1. Read `docs/requirements.md` (is it already a requirement? add an ID if new) and the relevant part of `docs/design.md`; check `docs/backlog.md` for known gaps and unverified areas.
2. **Server/logic change** → write the failing test first in `tests/test_server.py` (red), implement in `server.py` (green), refactor. Use fixtures `make_repo`, `add_scan`, `SARIF` there.
   New endpoint → add it to the API table in `docs/design.md` and a security/lifecycle test.
3. **UI change** → edit `static/*`; add/extend a test in `tests/test_ui_interactive.py` for behaviour; `python3 check.py`; for visual changes take a screenshot with `tests/cdp.py` (`page.screenshot`) in light **and** dark mode and look at it
   (recipe in `docs/engineering-method.md` §B3). The macOS/Windows web views differ from Chrome — say so if you could not check the real window.
4. **Run `python3 check.py`** — must be green.
5. If the change touches scanning, run one **real end-to-end scan** of a small repo with quick no-build languages (`javascript-typescript`, `actions`, `c-cpp`) in a temp data dir. Don't start a Gradle build unless asked (≈5–8 min).
6. Update docs in the same change: `CHANGELOG.md` (always), `docs/requirements.md` / `docs/design.md` / `README.md` when behaviour or API changes, `docs/backlog.md` when you find or fix a gap.
7. If asked to ship: bump `VERSION`, run the platform build script, and *run the built app from a temp data dir* (mount the DMG / run the exe) before saying it works.
8. Do **not** commit, push or tag unless the owner asks. (The repo has no commits yet at the time of writing.)

## Gotchas
- Dev mode data is `./data`; the packaged app's data is `~/Library/Application Support/CodeQL Validator` (mac) or `%LOCALAPPDATA%\CodeQL Validator` (Windows). They do not share repos/scans.
- A frozen app started from Finder has a bare `PATH`; `app.py` imports the login-shell env in the background (`ENV_READY`); scans wait for it. Windows GUI apps inherit the env, so this is skipped there.
- Restarting or quitting kills a running scan (both now ask/refuse first). Never use `--force` on the owner's client without asking.
- `detect_repo` recognises a Gradle line that starts with `./gradlew` (optionally after `- run:` / `run:`); wrappers, `working-directory:` other than the root and other build tools are not detected (backlog B3).
- Swift/C# are scanned only when the repository has a build command for them (`build_commands`); otherwise skipped with a note, never failed.
- `restart.sh` refuses (exit 3) while a scan/update runs in that client; `--force` overrides. Closing the window during a job asks for confirmation (`app.guard_close`).
- Windows support was written without a Windows machine: syntax and logic are unit-tested, the actual exe build/run is **unverified** (`docs/backlog.md` §Unverified has the checklist).
- Unexpected server exceptions return JSON 500 `{"error":"internal error"}` and are written to `<data>/error.log` — look there first when the packaged app misbehaves (it has no console).
- Use `rmtree()` / `long_path()` from `server.py` for deletes (Windows read-only files, >260-char paths), not `shutil.rmtree(..., ignore_errors=True)`; user-visible deletes use `strict=True`.

## Documentation map
| Need | Open |
|---|---|
| What the tool must do, acceptance criteria, status of each requirement | [docs/requirements.md](docs/requirements.md) |
| Architecture, data layout, API, scan pipeline, security model, UI rules, decisions and why | [docs/design.md](docs/design.md) |
| How it was built, what verification was really used, how to test/release, lessons learned | [docs/engineering-method.md](docs/engineering-method.md) |
| Open issues, unverified areas, ideas | [docs/backlog.md](docs/backlog.md) |
| Change history by date | [CHANGELOG.md](CHANGELOG.md) |
| Original owner requests, rebuild prompt, session chronology | [docs/history/](docs/history/) |
| Skills used (and what was applied) | [docs/skills/README.md](docs/skills/README.md) |
| What may be pushed to GitHub, identifier rules, first-push checklist | [docs/publishing.md](docs/publishing.md) |
| User-facing intro and usage | [README.md](README.md) |
