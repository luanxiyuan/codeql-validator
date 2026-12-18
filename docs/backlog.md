# Backlog, known gaps, unverified areas

Priority: **P1** blocks a stated requirement · **P2** worth doing soon · **P3** nice to have. Update this file whenever you find or close something.

## Unverified (written, but never run in the real environment)
| # | Area | What is missing | How to verify |
|---|---|---|---|
| U1 | **Windows end to end** (R D4) | Code paths and unit tests exist; nobody has built or run the exe on Windows | On Windows 10/11: `build_exe.bat` → portable exe starts and shows the UI → installer installs per-user → CodeQL tab → *Install* downloads `codeql-bundle-win64.tar.gz`, extraction succeeds (long paths), `cli/current` junction is created → scan a JS repo → cancel a scan and confirm child processes die (`taskkill /T`) → **Copy for AI** puts non-ASCII text in the clipboard → Java repo with `gradlew.bat` build command |
| U2 | Real window on macOS | Folder picker, clipboard (`pbcopy` path), sidebar drag/cursor, and the **close-while-scanning confirmation** (wiring checked against pywebview's Cocoa/WinForms source and its real event machinery; the native dialog itself never seen) | Run `./restart.sh`, start a scan, close the window → a "still running" dialog must appear; Cancel keeps the window |
| U3 | ~~Managed-bundle install and `brew upgrade`~~ | **Covered offline 2026-12-18** (`tests/test_cli_management.py`: check, download, SHA-256 mismatch, extraction, keep two versions, disk check, brew/download dispatch, bootstrap). Still never run against the real 1.2 GB bundle or `brew` | One real *Install* in a throw-away `CODEQL_VALIDATOR_HOME` (needs ~6 GB free) |
| U4 | Packaged mac app from Finder | Launched a copy from the shell, not by double-click; Java scan from the packaged app not run; env import from the login shell (up to 20 s) not timed in Finder launch | Install the DMG, double-click, scan a Java repo |
| U5 | ~~Branch-switched-during-scan warning, detached-HEAD display~~ | **Covered 2026-12-18** (fake-CLI pipeline test + UI test of the git bar) | |
| U6 | ~~Delete scan / delete repo buttons and update-check toasts~~ | **Covered 2026-12-18** (interactive tests with a stubbed `confirm()` and a mocked GitHub; mutation-checked) | |
| U7 | `.github/workflows/ci.yml` | YAML parses, but the workflow has never run (no remote); Inno Setup/WebView2 availability on the runner and the exe smoke step are assumptions | Push to GitHub, open the Actions run; the Windows job is also the first real Windows build (U1) |

## Known limitations / bugs
| # | Sev | Item | Notes |
|---|---|---|---|
| B1 | ~~P2~~ | ~~Closing the window / `restart.sh` kills a running scan without warning~~ **Done 2026-12-18**: `app.guard_close` (pywebview `confirm_close`) and `restart.sh` refusal (`--force` overrides; verified with a real scan in progress). A crash or `kill` still stops the scan | Native dialog unverified (U2) |
| B2 | ~~P2~~ | ~~Swift/C# cannot be scanned~~ **Done 2026-12-18**: per-language build commands (`build_commands`, UI fields, tested with the fake CLI). **Not run against real Swift/.NET** (no toolchain here). C# `--build-mode=none` was tried with CodeQL 2.27.6 without a .NET SDK: it hung for 5 min fetching dependencies, so it is not used | Try on a machine with Xcode / .NET; consider `none` for C# when a .NET SDK is present |
| B3 | ~~P2~~ | ~~one-line `run: ./gradlew …` not detected~~ **Fixed 2026-12-18** (`test_detect_single_line_run_gradlew`) | Still not handled: Gradle invoked via a wrapper script or `working-directory:` other than the root |
| B4 | ~~P3~~ | ~~hand-typed `./gradlew` on Windows~~ **Fixed 2026-12-18** (`normalize_build_command` at scan time too) | |
| B5 | P3 | macOS DMG is Apple Silicon only (built on an arm64 Mac); Intel Macs untested | Build with `--target-arch universal2` if a universal Python is available |
| B6 | P3 | Not notarized / signed (mac ad-hoc, Windows unsigned) | Needs paid accounts; users see Gatekeeper/SmartScreen prompts |
| B7 | ~~P3~~ | ~~`VERSION` stuck at 1.0.0 though features were added~~ **Bumped to 1.1.0 on 2026-12-18** | Bump `VERSION` and CHANGELOG for every shipped installer |
| B8 | P3 | Alert ids `<lang>-<index>` are only valid within one scan | Fine for now; matters if deep links are added |
| B9 | ~~P3~~ | ~~no drive list on Windows in the in-app folder browser~~ **Done 2026-12-18** (`@drives`; logic unit-tested, Windows UI unverified) | |
| B10 | P3 | Linux is untested (clipboard fallbacks, data dir) | Not a target |
| B11 | ~~P3~~ | ~~read-only/long-path deletes on Windows~~ **Fixed 2026-12-18** (`rmtree`/`long_path`, tested on POSIX; Windows behaviour unverified) | |

## Verification added 2026-12-18 (so you know what is automated now)
- Server logic, security gates, delete lifecycle, Windows branches (mocked): `tests/test_server.py`.
- `run_scan` against a fake CLI, offline CLI install/update, window glue: `tests/test_scan_pipeline.py`, `test_cli_management.py`, `test_app.py` (see engineering-method §B2b).
- Page renders and has no uncaught JS error: `tests/test_ui_smoke.py` (headless Chrome/Edge; mutation-checked).
- User-level flows (rule autocomplete, verdicts, before/after comparison, pills, snippet): `tests/test_ui_interactive.py` via `tests/cdp.py` (macOS/Linux; mutation-checked).
- CI definition exists but has never run (U7).

## Found and fixed by the new tests (2026-12-18)
- Two scans started in the same second shared a folder id and the second one crashed.
- A cancelled scan left its CodeQL process as a zombie until the app exited.
- A previous scan with a failed language made every alert of that language look "new" in the comparison.

## Ideas the owner may want (none requested yet)
- Scan only changed files / a single rule for speed (CodeQL supports `--sarif-category` / query selection; would need design).
- Compare against a *chosen* scan or the same branch only (today: always the previous successful scan, whatever its branch); list the **fixed** alerts (today only counted).
- Export a scan report (SARIF / Markdown) for a PR description.
- Windows support for `tests/cdp.py` (Chrome's pipe transport uses different handles there); until then the interactive UI tests run only on macOS/Linux.
