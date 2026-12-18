# Changelog

Format: newest first, grouped by date. Add an "Unreleased" section above the newest version while working; rename it when you bump `VERSION` and build. Source of each entry: the recorded sessions (see `docs/history/sessions.md`).

## Unreleased
### Changed
- Publishing clean-up: the build-command placeholder in the repository dialog no longer carries a Gradle flavour name taken from the first scanned project, project/user-specific paths and transcript names removed from `docs/history/` and `docs/skills/`; `.gitignore` extended; `docs/publishing.md` added; `tests/test_repo_hygiene.py` (forbidden names, personal paths, secrets, large/generated files) now part of `check.py` and CI.

## 1.2.0 — 2026-12-18
### Added
- **Swift and C# scanning**: a build command per language in the repository settings (`build_commands`); with a command the language is analysed with `--build-mode=manual --command=…`, without one it is skipped as before. Verified with a fake CLI only (no Xcode/.NET here).
- **Closing the window while a scan or CodeQL update runs asks for confirmation** (native pywebview dialog), and **`restart.sh` refuses while a job runs** (`--force` overrides). `restart.sh` refusal verified with a real scan in progress; the native dialog has not been seen on screen.
- Windows: the in-app folder browser can list drives (`@drives`).
- Tests: `test_scan_pipeline.py` + `fake_codeql.py` (the whole scan pipeline against a fake CLI), `test_cli_management.py` (download/verify/extract/prune/update offline), `test_app.py`; 15 interactive UI tests (delete buttons, update-check toasts, git bar, folder browser, build-command fields). 83 tests in total.
### Fixed
- Two scans started within the same second collided on the same folder (second one crashed); ids now get `-2`, `-3` … suffixes.
- Cancelling a scan left the CodeQL process unreaped (zombie) until the app exited.
- A hand-typed `./gradlew …` build command now also works on Windows (`gradlew.bat`).
- The before/after comparison no longer calls every alert of a language "new" when that language failed in the previous scan.
- A racy UI test (`location.reload()` read the old document) replaced by a reliable `Page.reload()`.
### Verified on macOS
`check.py` green (83 tests; the new tests were mutation-checked: checksum check, version pruning, update toast, repository cleanup). **Packaged 1.2.0 app** (DMG mounted, app copied out, temp data dir, version 1.2.0, signature valid): `build_languages` served; a scan with Swift selected and no command skipped Swift with the new message while JavaScript was scanned (`js/xss` found); after the fix a second scan reported "1 fixed · 0 new"; the two scans got different ids; the real `data/` was untouched.
### Not verified
Native close dialog, real Swift/.NET builds, the real 1.2 GB bundle download, Windows (backlog U1–U4, U7).

## 1.1.0 — 2026-12-18 (macOS DMG rebuilt; Windows installer not yet built on a real PC)
### Added
- **Before/after comparison** (R3.6): each scan is compared with the previous successful scan of the repository — "N fixed · N new · N unchanged" in the summary, a **new** badge on new alerts, and the verdict banner shows the rule's alert count in the previous scan. Alerts are matched by CodeQL's `primaryLocationLineHash` (moved code is not "new"); only languages that produced results in both scans are compared; a CodeQL version change is flagged. API: `GET /api/results` now returns `compare`, `result_languages`, and `new` per alert.
- `tests/test_ui_interactive.py` (8 tests) and `tests/cdp.py`: a stdlib Chrome DevTools Protocol client (pipe transport) that drives the page like a user — typing a rule, picking it with the keyboard, reading the verdict, badges, pills, snippet. macOS/Linux; skipped without a browser.
- **Windows 10/11 support** (2026-12-18): `codeql.exe` discovery; data in `%LOCALAPPDATA%\CodeQL Validator`; `cli/current` as a directory junction; process-tree cancel via `taskkill`; `\\?\` extraction of the long-path bundle; UTF-8 for every text file and subprocess; `gradlew.bat` rewrite in repo detection; Win32 clipboard; taskbar identity; hidden console windows. **Not yet built or run on a real Windows PC** (backlog U1).
- `build_exe.ps1` / `build_exe.bat`: PyInstaller one-folder app, Pillow-drawn `.ico`, portable zip, and an Inno Setup installer (`CodeQL-Validator-<ver>-setup.exe`) when Inno Setup 6 is installed.
- Clipboard fallbacks for Linux (`wl-copy`, `xclip`, `xsel`) — untested.
- `tests/` (unit + API tests, standard library; plus a headless Chrome/Edge UI smoke test that is skipped when no browser is found) and `check.py` (compile + `node --check` + tests; runs everywhere).
- `.github/workflows/ci.yml`: `check` on macOS and Windows, builds the DMG and the Windows installer/zip as artifacts, and smoke-runs the built exe (`--port 8766`). **Not yet run** (no remote); its first run is the first real Windows build.
- Project documentation for agents and humans: `AGENTS.md`, `CLAUDE.md`, `docs/` (requirements, design, engineering method, backlog, history, skills).
### Fixed
- Repo detection now finds a one-line `run: ./gradlew …` (backlog B3).
- Deleting a repository or scan result reports an error instead of silently succeeding when files cannot be removed; deletes clear read-only attributes (Windows) and use extended-length paths. Old CodeQL versions are cleaned up reliably on Windows.
- Unexpected exceptions in an API call return a JSON 500 (and are logged to `<data>/error.log`) instead of dropping the connection; invalid `Content-Length` → 400; bodies over 2 MiB → 413.
- Windows clipboard helper: checks allocation/lock failures, 64-bit-safe handle type, frees memory on failure (still unverified on Windows).
### Changed
- `server.py`: `CODEQL_EXE`, `app_data_dir()`, `set_current()`, `real_version_dirs()`, `POPEN_FLAGS`, `NOWIN`, `long_path()`, `rmtree()`, `log_error()`, `MAX_BODY`; `clone_tree` uses `cp -c` only on macOS; README gained a Windows section.
### Verified on macOS (2026-12-18)
- `python3 check.py` green: 43 tests (unit/API, UI smoke, interactive) — the UI tests were mutation-checked.
- **Packaged 1.1.0 app** (DMG mounted, app copied out, run from the shell against a temp data dir, Info.plist version 1.1.0, signature valid): real scan of a small repo found the seeded `js/xss` (app.js:2); after fixing the file, a second scan reported 0 alerts and the comparison said "1 fixed · 0 new" with `js/xss` 1 → 0. The scanned repo and the real `data/` were left untouched.
- Not verified: double-clicking the app from Finder, the real window's clipboard/folder picker, Intel Macs, Windows (backlog U1–U4).
- `dist/CodeQL-Validator-1.0.0.dmg` is still in `dist/` next to the new `1.1.0` DMG.

## 1.0.0 — 2026-12-03 (DMG rebuilt)
### Added
- **Remove a repository** from the header (trash icon) as well as the settings dialog; **delete a scan result** (trash icon next to the scan dropdown) via `DELETE /api/scans?repo=&scan=`. Both ask for confirmation; both are refused with 409 while a scan runs on them.
### Changed
- **"Check for updates" now reports its result**: "Update available x → y", "You're up to date (CodeQL x)", "Could not check for updates: <reason>", or "CodeQL x is available to install"; the button shows "Checking…" and is disabled while the request runs; the dialog says "Not checked yet" / "Update check failed" instead of a false "Up to date".

## 1.0.0 — 2026-12-01 (initial build, same day iterations)
### Added
- Local web client around the CodeQL CLI: repositories with **Detect**, scan (per-language create + analyze, SARIF), results like GitHub's alert list, **rule filter with autocomplete**, three-state verdict banner, severity/language/path/message filters, ignore globs, code snippets, data-flow steps, live job log with cancel.
- CodeQL CLI management: version/latest check against `github/codeql-action`, managed bundle install with SHA-256, Homebrew update, periodic and pre-scan checks, optional auto-install, `--update` / `--bootstrap` flags.
- Native desktop window (pywebview) instead of a browser tab; dependencies and CodeQL built into the tool folder; `setup.sh`, `run.sh`, `restart.sh` (kills only its own processes).
- Branch awareness: scans never switch branches; branch/commit/uncommitted files recorded and shown; warning if the branch changed mid-scan.
- Persistence in `data/`; `CODEQL_VALIDATOR_DATA` override.
- Installable macOS app: `build_dmg.sh` → `dist/CodeQL-Validator-1.0.0.dmg` (icon, ad-hoc signed, data in Application Support, free port, login-shell environment import).
- UI redesign: sidebar of repositories, CodeQL status at the bottom, log drawer (80 % width, click-outside closes, "Scanning…" pill), always-visible scrollbars, draggable/remembered sidebar width, multi-select severity pills, dark mode.
- **Copy for AI**: per alert and "Copy N for AI" (cap 25) — Markdown with context, task checklist, code and data flow.
### Fixed (same day)
- Swift/C# no longer fail the whole scan (skipped with a note); detection prefers the languages of the repo's CodeQL workflow.
- Tests could delete the user's data; storage is now overridable and tests use throw-away folders.
