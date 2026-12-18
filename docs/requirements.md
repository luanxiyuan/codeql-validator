# Requirements

Status legend: ✅ implemented and verified as stated · 🟡 implemented, verification incomplete (see note) · ⬜ not done.
Provenance: **O** = stated by the owner in a session (dated), **D** = derived from the code/README by whoever archived this, **A** = agreed in conversation.
Chronology and the owner's wording are in [history/](history/).

## 1. Purpose
Developers fix a CodeQL code-scanning alert, then use this tool to **confirm the fix locally before delivering it**: run the same CodeQL scan as CI on a
local repository, filter the result by rule, and — if the rule has no alert — the change works. (O, 2026-12-01)

Primary user: a developer on a repository that has a GitHub CodeQL workflow. First real target: an Android app (Java/Kotlin + JavaScript + C/C++ + GitHub Actions).

## 2. Functional requirements

| ID | Requirement | Acceptance criteria | Status | Prov. |
|---|---|---|---|---|
| R1 | **Register local repositories** by picking a folder (native folder dialog; in-app browser as fallback) | Add / edit / remove; persisted across restarts; name, path, languages, suite, Java build command, ignore globs | ✅ | O |
| R1.1 | **Detect** fills the form from the repo | Languages = those in the CodeQL workflow matrix (`.github/workflows/codeql*.yml`); other languages found in the tree are only *offered*, unticked; suite from `queries:` (default `security-extended`); build command from the `./gradlew …` line; `actions` added when workflows exist | ✅ | O/A |
| R1.2 | Ignore globs hide build output GitHub never scans | Defaults `**/build/**`, `**/.codeql/**`, `**/node_modules/**`, `**/.gradle/**`; shown as "N hidden" | ✅ | O |
| R2 | **Scan with a built-in CodeQL CLI**, same as CI | Per language: `database create` (`--build-mode=none`, or `manual` + build command for Java/Kotlin) then `database analyze <pack>:codeql-suites/<lang>-<suite>.qls --download --format=sarif-latest`; shared `--common-caches` in the tool's data; DB deleted after analysis, SARIF kept | ✅ (real scans of JS/C++/Actions and Java verified 2026-12-01) | O |
| R2.1 | One job at a time, live log, cancel | Log streams in a drawer; cancel kills the whole process tree **and reaps it**; second job refused; **closing the window while a scan/update runs asks for confirmation** (native dialog via pywebview `confirm_close`) | ✅ mac cancel (fake CLI test) · 🟡 Windows (`taskkill /T` untested) · 🟡 close dialog: wiring verified against pywebview's source and event machinery, dialog itself never seen | A |
| R2.2 | Languages that need a build (Swift, C#) are scanned **only when the repository has a build command for them**; otherwise **skipped with a note**, never failed | Repository settings show one build-command field per selected build-only language (`build_commands`); with a command → `--build-mode=manual --command=…`; without → `SKIPPED swift: needs a build command…`, scan succeeds, result shows "not scanned: swift"; scanning *only* skipped languages fails with a clear message | ✅ command lines verified with a fake CLI; 🟡 never run against a real Swift/.NET build (no toolchain here) | O (bug 2026-12-01) / A (commands 2026-12-18) |
| R2.3 | **Never change the branch.** Record where the scan ran | Read-only git only; each scan stores branch/detached, commit, subject, dirty file count + sample; warn if branch/commit changed during the scan; scan dropdown label `time · branch@commit (+N uncommitted) · status` | ✅ (mid-scan-switch and detached-HEAD paths only compile-checked) | O |
| R3 | **Results look like GitHub's alert list** | Per alert: severity (critical/high/medium/low from `security-severity`, else error/warning/note), rule name + id, `path:line`, message, highlighted code snippet, data-flow steps, rule description, tags | ✅ | O |
| R3.1 | **Filter by rule with an autocomplete dropdown** listing *every rule that ran*, with alert counts | Keyboard navigable; `/` focuses it; quick chips for rules that have alerts | ✅ | O |
| R3.2 | **Verdict banner** when a rule is selected | Green = evaluated, 0 alerts (fixed); red = N remain; yellow = rule did not run in this scan (language not scanned) → *not* proof of a fix | ✅ | O/A |
| R3.3 | Other filters | Severity as multi-select **pills** (all 7 levels always shown, counts follow the other filters); language; path; message text; Reset | ✅ | O (2026-12-01) |
| R3.4 | Scan history per repository | Dropdown, newest first; **delete a scan result** with confirm; not while it is running (409) | ✅ delete verified by tests 2026-12-18 | O (2026-12-03) |
| R3.5 | **Copy for AI** | Per alert and "Copy N for AI" (current filters, cap 25): Markdown with repo/branch/commit/dirty info, scanner version, a 5-step fix task, rule/severity/CWE tags, CodeQL message, numbered code with `>` on the hit line, data flow (≤15 steps) with code per step, rule rationale | ✅ | O (2026-12-01) |
| R3.6 | **Before/after comparison** | Each scan is compared with the previous *successful* scan of the same repository: counts of fixed / new / unchanged alerts (matched by CodeQL's `primaryLocationLineHash`, so moved code doesn't count as new), a "new" badge on new alerts, and the verdict banner states how many alerts the selected rule had in the previous scan. Only languages that produced results in **both** scans are compared; a different CodeQL version is flagged. First scan: no comparison | ✅ unit + interactive tests; not seen in the real window | A (2026-12-18, proposed by the agent, not yet reviewed by the owner) |
| R4 | **Keep CodeQL up to date** | CodeQL tab shows source, installed version, latest `github/codeql-action` release, last check; auto-check every N h (default 12) and before each scan; manual *Check now*; install managed bundle (SHA-256 verified, previous version kept) or `brew upgrade --cask codeql`; optional auto-install; `--update` flag for cron/launchd; GitHub token from env or `gh auth token` | ✅ check path verified · 🟡 bundle download and brew update never exercised end to end | O |
| R4.1 | **"Check now" tells the user the outcome** | Toast: update available x→y / up to date (version) / could not check (reason) / available to install; button shows "Checking…" and is disabled meanwhile; status says "Not checked yet" / "Update check failed" instead of a false "Up to date" | ✅ (syntax-checked only in 2026-12-03; not clicked in the real window) | O (2026-12-03) |
| R5 | **Repository removal** | Trash button in the repo header + settings dialog button, confirm, removes entry and scan history but never the folder; refused while a scan runs on it | ✅ | O (2026-12-03) |
| R6 | Persistence and safety of user data | Repos, settings, scans persist; override with `CODEQL_VALIDATOR_DATA` (config+scans) / `CODEQL_VALIDATOR_HOME` (everything); tests never touch real data | ✅ | O (after data loss 2026-12-01) |

## 3. Delivery requirements

| ID | Requirement | Acceptance criteria | Status | Prov. |
|---|---|---|---|---|
| D1 | **A desktop client, not a web page**; dependencies built in | Native window (pywebview); `.venv`, CodeQL CLI, query-pack cache all inside the tool folder; first run installs them (copy installed CodeQL with APFS clone, or download bundle after a free-disk check ≥ ~5× archive) | ✅ window start verified headless; 🟡 window never seen on screen by the agent (macOS blocked capture) | O |
| D2 | `restart.sh` opens the client | Stops the previous instance (pid file + port, only its own processes — never an unrelated program), starts in background, waits until it answers; log `data/app-<port>.log`; **refuses (exit 3) while that client runs a scan/update** unless `--force` | ✅ | O / A (guard 2026-12-18) |
| D3 | **Installable macOS app** | `./build_dmg.sh` → `dist/CodeQL-Validator-<ver>.dmg` with drag-to-Applications; own icon; ad-hoc signed (not notarized); data in `~/Library/Application Support/CodeQL Validator`; free port; loads login-shell env (PATH, JAVA_HOME) | ✅ mounted DMG, ran copy against temp data, scan OK · 🟡 Apple-Silicon build only; not double-clicked from Finder | O (2026-12-01) |
| D4 | **Installable Windows app** | `build_exe.bat` → `-setup.exe` (Inno Setup, per-user, no admin) + `-portable.zip`; data in `%LOCALAPPDATA%\CodeQL Validator`; WebView2 runtime; CodeQL `win64` bundle; `codeql.exe` discovery | 🟡 code + unit tests done; **exe never built or run on Windows** | O (2026-12-18) |
| D5 | CodeQL CLI is **not** redistributed in installers | Installers contain no CodeQL; first-use download from GitHub | ✅ | A |

## 4. UI requirements (all O, 2026-12-01 unless noted)
- Single screen, **left sidebar** of repositories (+ CodeQL status/update dot at the bottom); sidebar width **draggable** (180–480 px, remembered, double-click resets to 248).
- **Log drawer** from the right, **80 % of the main panel**, closes on click outside / Esc / ×; a "Scanning…" pill brings it back.
- **Always-visible scrollbars** (14 px) everywhere (macOS hides overlay bars; the owner could not find the page scrollbar).
- Add/edit repo and CodeQL settings are dialogs, not tabs. Dark mode follows the system.
- Look and feel rules: [design.md](design.md) §9.

## 5. Security requirements (A — the build command of a scanned repo is executed)
Loopback only; per-run token on every API call; reject foreign `Host`/`Origin`; no path traversal in snippet endpoint; static files only from `static/`; scan/repo ids validated; no network access except GitHub (release check, bundle download) and the CodeQL pack registry.

## 6. Non-functional
- Python standard library only on the server; `pywebview` is the single runtime dependency. Python ≥ 3.11.4 (uses `tarfile` extraction filters; developed on 3.14).
- Vanilla HTML/JS/CSS; no build step, no framework, no CDN.
- macOS (Apple Silicon verified; Intel not built) and Windows 10/11 x64. Linux is not a target (code has fallbacks but is untested).
- Local results match GitHub only if CodeQL version, suite and languages match CI; the CodeQL tab and scan log say when they don't.

## 7. Out of scope (decided)
Swift/C# scanning (needs per-language build support); notarization/code signing (needs paid accounts); uploading results to GitHub; multi-user or remote use; bundling CodeQL.
