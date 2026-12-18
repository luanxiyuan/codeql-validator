# Design

Companion to [requirements.md](requirements.md). Describes how the tool is built and **why** (decisions section). Line numbers are deliberately not used; grep for the function names.

## 1. Architecture
```
┌─────────────── app.py ───────────────┐        ┌─────────────────────── server.py ───────────────────────┐
│ pywebview window (WebView2 / WKWebView)│ HTTP  │ ThreadingHTTPServer on 127.0.0.1:<port>                    │
│  └ loads http://127.0.0.1:<port>/ ────┼───────▶│  Handler._handle → route(method, path, query, body)        │
│ js_api: copy_text, pick_folder        │        │  static/ (index.html gets {{TOKEN}} substituted)           │
│ imports login-shell env (mac, frozen) │        │  background: auto_check_loop (GitHub release check)        │
└───────────────────────────────────────┘        │  one Job at a time (thread) → subprocess codeql / brew     │
                                                  └────────────────────────────┬──────────────────────────────┘
                                                                               ▼
                                         data/  cli/ · codeql-cache/ · scans/ · config.json   (+ the user's repo, read-only except build output)
```
- `app.py` registers `guard_close` on the window's `closing` event: it sets `window.confirm_close = server.job_running()`; pywebview then shows its native confirm dialog (message `CLOSE_MESSAGE`) *after* the handlers run, on the UI thread (do **not** open a dialog inside the handler — Cocoa would deadlock).
- `app.py` starts the server on a thread (port 8765 in dev, `0` = any free port when frozen), opens the window, and on close calls `server.cancel_job()` and shuts the server down.
- `server.py` also runs standalone (`python server.py [--port] [--no-browser] [--update] [--bootstrap system|download]`) — used by `run.sh --update` and tests.
- UI ↔ server is JSON over `fetch` with header `X-Token`. The UI polls `/api/job?since=<n>` for log lines (no websockets).

## 2. Modules in `server.py` (in file order)
| Section | Key functions | Notes |
|---|---|---|
| paths/config | `app_data_dir`, `DATA`, `USER_DATA`, `load_config`, `save_config` | atomic save via tmp+replace; `DEFAULT_CONFIG` keys: `repos, auto_check, check_interval_hours, check_before_scan, auto_install` |
| CLI discovery | `managed_bin`, `system_bin`, `codeql_bin`, `cli_version`, `cli_info` | managed (`data/cli/current/codeql/<codeql[.exe]>`) wins over `PATH` / known locations; `source` ∈ managed / homebrew / system / none |
| release check | `gh_token`, `bundle_asset_name`, `check_latest` | asset names `codeql-bundle-osx64 / linux64 / linux-arm64 / win64 .tar.gz` from `github/codeql-action` releases |
| file helpers | `long_path`, `rmtree` (`strict=True` raises), `_force_remove` | Windows `\\?\` paths; clears read-only attributes; used for every delete |
| jobs | `Job`, `start_job`, `job_running`, `run_cmd`, `kill_proc` (cancel also `wait()`s the child), `cancel_job`, `POPEN_FLAGS`, `NOWIN` | single `current_job`; log lines held in memory |
| install/update | `install_bundle`, `set_current`, `real_version_dirs`, `clone_tree`, `bootstrap_from_system`, `update_cli`, `auto_check_loop` | keeps current + previous version dir |
| repositories | `detect_repo`, `sanitize_repo` | |
| scanning | `git_info`, `run_scan`, `write_meta`, `list_scans` | |
| results | `glob_regex`, `severity_of`, `load_results`, `read_snippet` | SARIF → rules + results |
| copy for AI | `code_block`, `build_ai_text` | `AI_MAX_ALERTS = 25` |
| HTTP | `Handler`, `route`, `make_server`, `main` | |

## 3. Data layout
Dev mode: `./data`. Packaged: mac `~/Library/Application Support/CodeQL Validator`, Windows `%LOCALAPPDATA%\CodeQL Validator`, Linux `~/.local/share/codeql-validator`.
```
config.json                      repos[], settings
cli/<x.y.z>/codeql/              extracted bundle (or APFS clone of the installed one)
cli/current -> <x.y.z>           symlink (mac/linux) · directory junction (Windows, no admin needed)
codeql-cache/packages/           query packs (passed as --common-caches)
scans/<repo_id>/<YYYYMMDD-HHMMSS>/meta.json, <language>.sarif      (database dir exists only during a scan)
app-<port>.log / .pid            written by restart.sh only
error.log                        unexpected server exceptions (JSON 500s), appended by `log_error`; truncated above 1 MiB
```
Env overrides: `CODEQL_VALIDATOR_HOME` moves **everything**; `CODEQL_VALIDATOR_DATA` moves only `config.json` + `scans/` (the CLI and pack cache stay in `DATA`).

`meta.json`: `id, repo_id, repo_name, languages[], suite, codeql_version, started, finished, status (running|succeeded|failed|cancelled), errors{lang:msg}, skipped{lang:reason}, git{is_git, branch, detached, commit, subject, dirty_files, dirty_sample[]}, git_changed_during_scan?`.
Repo record: `id (8 hex), name, path, languages[], suite ∈ {code-scanning, security-extended, security-and-quality}, java_build_command, build_commands{lang: command} (only for `BUILD_LANGUAGES` = swift, csharp), excludes[]`.
Scan ids are `YYYYMMDD-HHMMSS`, with `-2`, `-3`… appended if that folder already exists (two scans within one second).

## 4. HTTP API (all under `/api/`, JSON, header `X-Token`)
| Method + path | Purpose |
|---|---|
| `GET /state` | repos (with scan counts), `cli` info, settings, language/suite lists, `build_languages`, default excludes, current job |
| `PUT /settings` | `auto_check, check_before_scan, auto_install, check_interval_hours` |
| `GET /detect?path=` | `detect_repo` result for the Add dialog |
| `GET /fs?path=` | directory listing for the in-app folder browser; on Windows `path=@drives` lists drives and a drive root's `parent` is `@drives` |
| `POST /repos` · `PUT/DELETE /repos/<id>` | create / update / remove (DELETE → 409 while a scan runs on it; also deletes its scans) |
| `GET /scans?repo=` · `DELETE /scans?repo=&scan=` | list / delete a scan (409 while it runs; id must match `[\w-]+`) |
| `GET /results?repo=&scan=` | `{scan, rules[], results[], excluded, result_languages[], compare}` parsed from SARIF; `compare` = before/after vs the previous successful scan (null for the first scan), each result then has `new` |
| `GET /snippet?repo=&path=&line=&end=` | code lines for an alert; rejects paths outside the repo |
| `POST /alert-text` | body `{repo_id, scan_id, ids[]}` → `{text, count, truncated}` (Markdown for AI) |
| `POST /scan` | body `{repo_id, languages[]}` → starts a job |
| `GET /job?since=` · `POST /job/cancel` | job view with new log lines / cancel |
| `POST /cli/check` · `POST /cli/update` | refresh latest-release info / install-or-update CodeQL (job) |
Errors: `ValueError/KeyError/RuntimeError/OSError` → 400 `{error}`; bad `Content-Length` → 400; body > 2 MiB (`MAX_BODY`) → 413; unknown → 404; busy → 409; bad token/host/origin → 403; any other exception → 500 `{"error":"internal error"}` + traceback in `error.log`.
Non-API paths serve files under `static/` only (containment checked; `index.html` gets the token).

## 5. Scan pipeline (`run_scan`)
1. Wait for `ENV_READY` (frozen mac app imports login env). Find binary (`codeql_bin`); if `check_before_scan`, refresh latest (≤ 1/h) and log/auto-update.
2. Create `scans/<repo>/<id>/`, write `meta.json` (status running) with `git_info` (read-only git).
3. For each selected language: `database create <out>/db-<lang> --language=<lang> --source-root=<repo> --overwrite --common-caches=<cache>` + (`--build-mode=manual --command=<build>` for java-kotlin with a command, else `--build-mode=none`);
   a command comes from `java_build_command` (java-kotlin) or `build_commands[lang]`, passed through `normalize_build_command` (Windows: `./gradlew` → `gradlew.bat`); languages in `LANGUAGES` flagged "needs build" other than java-kotlin **without a command are skipped**. Then `database analyze <db> <pack>:codeql-suites/<lang>-<suite>.qls --download --threads=0 --format=sarif-latest --output=<lang>.sarif`. DB removed after each language.
4. Per-language errors are recorded in `meta.errors`; scan status `failed` if any language failed or all were skipped; cancel → `cancelled`.
5. Re-read git info; if branch/commit changed → `git_changed_during_scan` + warning.
`LANGUAGES` maps UI language → (query pack, suite prefix, needs build): java-kotlin (java), javascript-typescript (javascript), c-cpp (cpp), actions, python, csharp, go, ruby, swift.

## 6. Results model (`load_results`)
- One SARIF per language. Rules come from `tool.driver.rules` — **a rule present with 0 results means "evaluated, no alerts"**; that is what makes the green verdict possible.
- Severity: `security-severity` ≥9 critical, ≥7 high, ≥4 medium, else low; if absent, `problem.severity`/level → error/warning/note.
- Alerts whose path matches an exclude glob are counted in `excluded` and dropped. `glob_regex`: `**/` any dirs, `**` anything, `*` within one segment.
- First codeFlow/threadFlow only, ≤60 steps. SARIF message links (markdown links with a numeric target) are flattened to their text.
- Alert ids are `<language>-<index>` (stable within one scan only).
- **Comparison** (`load_results(..., compare=True)`, used only by `GET /results`; copy-for-AI does not need it): baseline = newest earlier scan with `status == succeeded` and SARIF files (`previous_scan_id`).
  Identity of an alert = `rule | path | primaryLocationLineHash` (fallback `rule | path | line:<n>` when CodeQL gave no fingerprint). Only languages with a SARIF in **both** scans are compared (`result_languages`), so a language that failed or wasn't scanned before is never "all new".
  `compare` = `{scan_id, started, git, codeql_version, same_codeql, fixed, new, unchanged, fixed_by_rule, rule_counts}`; `rule_counts[rule]` is the rule's count in the previous scan (absent if that rule wasn't evaluated then).

## 7. Security model
Threat: a web page or local process tricking the loopback server into running a repo's build command or reading files.
Controls: bind `127.0.0.1`; random per-run `TOKEN` (`secrets.token_urlsafe`) injected only into `index.html`; `Host` ∈ {127.0.0.1, localhost}; `Origin` (if sent) loopback; ids regex-validated; `read_snippet` resolves and checks containment; static handler checks `STATIC in target.parents`;
`X-Content-Type-Options: nosniff`, `Cache-Control: no-store`. Tests: `tests/test_server.py::HttpApi`.

## 8. Cross-platform design (macOS ↔ Windows)
| Concern | macOS | Windows |
|---|---|---|
| Data dir | `~/Library/Application Support/…` | `%LOCALAPPDATA%\CodeQL Validator` |
| CodeQL binary | `codeql` | `codeql.exe` (`CODEQL_EXE`), extra lookup in `%USERPROFILE%\codeql`, `C:\codeql`, `C:\tools\codeql` |
| `cli/current` | symlink | **junction** via `mklink /J` (symlinks need admin) → `set_current`; removing a junction uses `os.rmdir` |
| Bundle copy | `cp -c -R` (APFS clone) then fallback `copytree` | `copytree` |
| Extraction / deletes | `tarfile` filter `data` | same via `long_path()` (`\\?\` prefix; bundle paths > 260 chars); `rmtree` clears read-only attributes |
| Child processes | `start_new_session` + `killpg` | `CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW` + `taskkill /F /T` |
| Gradle command | `./gradlew …` | detect rewrites to `gradlew.bat …` (cmd can't run `./gradlew`) |
| Clipboard | `pbcopy` | Win32 `CF_UNICODETEXT` via ctypes (`copy_windows`) |
| Login env import | yes (frozen) | skipped |
| Taskbar identity | app name set via `NSBundle` | `SetCurrentProcessExplicitAppUserModelID` |
| Text encoding | UTF-8 everywhere (`encoding="utf-8"`) — default codepage on Windows is cp1252 | |
| Packaging | PyInstaller `--windowed` + codesign ad-hoc + `hdiutil` DMG; icon from headless Chrome screenshot → `iconutil` | PyInstaller one-folder + Inno Setup installer + portable zip; icon drawn with Pillow → `.ico`; separate `.venv-win` |
| Dev launchers | `setup.sh run.sh restart.sh` | none (use venv python) |

## 9. UI (static/)
Structure (`index.html`): `aside.side` (repo list, CodeQL status button, resizer) · `main.main` (header with scan dropdown/delete/edit/remove/Run scan, branch bar, `section.check` rule box + quick chips, `section.filters`, verdict banner, alert list) · `aside#drawer` (log) · modals `repoModal`, `browseModal`, `cliModal` · toast.
Verdict banner and alert list also show the comparison (`renderCompare`, `.badge-new`, a "Previous scan (…): N alerts." line). State in `app.js`: `S` (server state), `repoId` (localStorage `cv.repo`), `data` (current results), `jobPoll`; sidebar width in `cv.sidebar`. Rendering is plain template strings with `esc()` for every dynamic value (**always escape**).
Look and feel — the subset of the *taste* skill that fits a product UI (see [skills/](skills/README.md)):
- one accent (cobalt `#2f62d9`, dark `#6b93f2`), neutral zinc surfaces, **no purple glow, no gradients**; severity colours are semantic tokens (`--crit … --note`, `--ok/--bad/--warn` + `-soft`).
- radius scale: controls 8 px, cards 12 px, chips pill; system font stack (SF / Segoe UI); monospace for code.
- SVG line icons (24 px viewBox, stroke), never emoji; designed loading / empty / error states; verdict as a clear coloured card.
- 14 px always-visible scrollbars; dark mode via `prefers-color-scheme`; drawer 80 % width; sidebar 180–480 px.
- Copy to clipboard goes through `window.pywebview.api.copy_text` when present (the web view's own clipboard is unreliable), else `navigator.clipboard`.

## 10. Packaging
`VERSION` (plain text) → both build scripts. PyInstaller: `--windowed --add-data static:static` (`;` on Windows); frozen detection `sys.frozen`, assets at `sys._MEIPASS`.
DMG: bundle id `com.local.codeql-validator`, `CFBundleShortVersionString` from VERSION, ad-hoc `codesign --deep`; DMG = app + `/Applications` symlink (UDZO). Not notarized.
EXE: `build_exe.ps1` → portable zip always, `…-setup.exe` if Inno Setup 6 is present (`PrivilegesRequired=lowest`, per-user install, optional desktop icon). Unsigned (SmartScreen warning).

## 11. Key decisions and why
| # | Decision | Reason / alternative rejected |
|---|---|---|
| 1 | Local HTTP server + pywebview window | Owner wanted "a client, not a browser tab" yet a light stack; Electron is heavy; a Tk UI can't look like GitHub's alert list |
| 2 | Server is stdlib-only | Nothing to install beyond pywebview; easy to freeze |
| 3 | Copy the installed CodeQL into `data/` (APFS clone) instead of using it in place | Self-contained app; no extra disk; independent of Homebrew upgrades |
| 4 | CodeQL not shipped inside installers | License forbids redistribution → first-use download with SHA-256 check |
| 5 | Scan the working tree as is; never switch branch | Safe for the user's repo; scan records which branch/commit and dirty files so results are interpretable |
| 6 | Delete DBs, keep SARIF | DBs are huge (GBs); SARIF is all the UI needs |
| 7 | Tri-state verdict | A rule that didn't run (language not scanned) must not look like a fix |
| 8 | Detect uses the CI workflow's languages | Matches what GitHub shows; stray Swift/Python files in sub-modules caused a failure on 2026-12-01 |
| 9 | Skip build-only languages instead of failing | CodeQL rejects `--build-mode=none` for Swift/C#; the tool has no build recipe for them |
| 10 | Token + Host/Origin checks on a loopback server | Build commands execute; DNS-rebinding/CSRF protection is required |
| 11 | Two data env vars (`HOME` vs `DATA`) | Lets tests relocate user data without moving the multi-GB CLI; both must be set in tests |
| 12 | Copy-for-AI capped at 25 alerts | Keeps the paste usable; UI says when truncated |
| 13 | Windows junction instead of symlink; `taskkill /T`; `\\?\` extraction | Symlinks need admin; Gradle/Java child trees must die on cancel; bundle has long paths |
| 14 | Inno Setup + portable zip for Windows | Real installer without code-signing cost; zip as fallback when Inno isn't installed |
| 15 | Vanilla JS, no framework/build | Tiny surface, ships as-is inside PyInstaller |
