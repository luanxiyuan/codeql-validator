# Engineering method

Two parts, deliberately kept apart so nobody mistakes intent for history:
- **Part A — what was actually done** to build this tool (reconstructed from the recorded sessions, 2026-12-01 → 2026-12-18).
- **Part B — the method to use from now on** (prescribed; Part A's weaknesses are fixed here).

## Part A — How the tool was actually built

### A1. Honest summary
- **No TDD, no automated tests existed** until 2026-12-18 (when `tests/` and `check.py` were added during archiving). Development was *implement → statically check → verify by hand against real artifacts → report what was and wasn't checked*.
- Work was done by an AI agent in conversation with the owner, who gave short product requests and bug reports; the agent chose the implementation.
- No CI, no git history (the repository has no commits), no code review.

### A2. The loop that was used
1. **Understand** — read `README`, `app.py`, `server.py` outline, `static/` before touching anything ("familiarize with this project first").
2. **Small patches** — edits were applied as scripted string replacements (`python - <<EOF … s.replace(old, new)`), each asserting the old text existed.
3. **Static checks** — `python -m py_compile` / `ast.parse` for Python, `node --check static/app.js` for the UI script.
4. **Black-box verification on real things** (this was the real safety net):
   - HTTP API driven with `curl`/scripts against a server started on a throw-away data dir (token, foreign `Host`, foreign `Origin`, `../` in snippet path all rejected).
   - **A real scan** of the owner's real Android repo using only quick languages (`javascript-typescript`, `c-cpp`, `actions`): the first scan reproduced two C++ alerts that GitHub also showed; a later scan evaluated 126 rules and found 7 alerts. A full Java/Kotlin scan (Gradle, ≈5–8 min) was run only when needed (it proved a `java/sensitive-log` fix).
   - **UI driven in headless Chrome (puppeteer)** against a temp data dir: main view, rule autocomplete, the three verdicts, expanded alert, dialogs, language popover, empty state, severity pills (counts verified on a real 57-alert result), sidebar drag limits (180/480), drawer = 80 %, click-outside/Esc/× close. Screenshots inspected by the agent.
   - `restart.sh` scenarios: nothing running, restart replaces the pid, port taken by a foreign program (refuses, exit 1), stale pid file, **reused pid** (pid file containing 1 must not kill launchd).
   - Persistence: add repo → scan → restart server → both still there (temp data dir).
   - DMG: build, mount, copy the app out as an installer would, run the copy against a temp data dir, scan.
5. **Report with a "not verified" list** — every handoff named what was not exercised (real window, Finder double-click, Java scan from the packaged app, bundle download, brew update…). Keep doing this.
6. **Rebuild the DMG** after UI changes when the owner wanted to install.

### A3. Incidents that shaped today's rules
| Date | What happened | Rule it produced |
|---|---|---|
| 2026-12-01 | Test cleanup ran `rm -rf data/scans data/config.json` in the live folder and wiped the owner's repositories and scan history | `CODEQL_VALIDATOR_DATA`/`HOME`; tests use temp dirs; never touch `data/` (AGENTS.md rule 1) |
| 2026-12-01 | `restart.sh` could have killed an unrelated process via a stale/reused pid | `is_ours()` check by command line; refuse when the port belongs to someone else |
| 2026-12-01 | Scan failed because detection ticked Swift (files in a sub-module); CodeQL rejects `--build-mode=none` for Swift | Detect follows the CI workflow; build-only languages are skipped, not failed |
| 2026-12-01 | Owner asked whether a scan changes branches | Read-only git; branch/commit/dirty recorded and shown; mid-scan switch warning |
| 2026-12-01 | A "fixed" claim was wrong: the first fix of a `sensitive-log` alert only covered one of two log sites; `split("?")` did not stop CodeQL's taint tracking | Verify fixes with a **real scan of that branch**, not by reading the diff (this is the tool's whole purpose) |
| 2026-12-03 | "Check for updates" only said "Checked" | Every user action must report its outcome (R4.1) |
| 2026-12-18 | Writing the first tests exposed that a one-line `run: ./gradlew …` is not detected | Backlog B3 — tests find things reading code doesn't |

### A4. Skills used
Only one design skill, once: **taste-skill** (`design-taste-frontend`, MIT) for the 2026-12-01 UI redesign — used for its *general* rules only because it targets landing pages, not product UI.
Details and the copy of the skill: [skills/README.md](skills/README.md). Skills that existed in the owner's *other* repository (ticket/CodeQL-fix workflow) were the context in which the tool was needed; they are not part of this tool.

## Part B — Method from now on

### B1. Definition of done (every change)
1. `python3 check.py` is green (compile, `node --check`, unit/API tests).
2. New behaviour has a test that failed first (server logic), or a recorded manual/headless check (UI).
3. `CHANGELOG.md` updated; requirement/design/README updated if behaviour or API changed; `docs/backlog.md` updated for gaps found or closed.
4. The handoff message lists **verified** vs **not verified**, naming the real environment (headless Chrome vs real window; mac vs Windows).

### B2. TDD for server logic (red → green → refactor)
1. Write a test in `tests/test_server.py` that expresses the behaviour. Reuse fixtures: `make_repo(path)` (java + js + CodeQL workflow), `add_scan(repo, scan_id)` (meta + SARIF with 2 rules, 2 alerts, one under `build/`), `SARIF`.
   - Pure function → plain `unittest.TestCase`.
   - HTTP behaviour → `HttpApi` (real server on port 0; `auto_check_loop` is patched out so tests never hit GitHub).
   - Platform branches → `mock.patch.object(server, "IS_WIN", True)` etc.
2. Run it and **watch it fail for the right reason**: `python3 -m unittest tests.test_server.Results.test_x -v`.
3. Implement the minimum in `server.py`. Run the single test, then `python3 check.py`.
4. Refactor only with the suite green. Mutation sanity check for security code: break the guard on purpose and confirm a test fails (done for `read_snippet` on 2026-12-18).
5. Never let a test read or write `data/`: the module header sets `CODEQL_VALIDATOR_HOME` and `CODEQL_VALIDATOR_DATA` to a temp dir and asserts it before importing `server`. Keep that header when adding test files (a new test file must repeat it, or import `tests.test_server` first).
What is **not** unit-testable and needs the real CLI: `run_scan` end to end → use B4.

### B2b. Test inventory (what protects what)
| File | Covers | Needs |
|---|---|---|
| `tests/test_server.py` | pure functions, detect/sanitize, results parsing, **before/after comparison**, Windows branches (mocked), HTTP security gates, API lifecycle, folder browser | stdlib |
| `tests/test_scan_pipeline.py` + `tests/fake_codeql.py` | `run_scan` end to end with a **fake CodeQL CLI** (script steered by env vars): exact command lines, build commands, skipping, per-language failure, cancel (+ process reaped), branch switched mid-scan, detached HEAD, non-git folder, unique scan ids | POSIX |
| `tests/test_cli_management.py` | release check, bundle download + SHA-256 + extraction (tiny tar.gz), keep-two-versions, disk check, brew/download dispatch, bootstrap from an installed CLI — all offline | POSIX |
| `tests/test_repo_hygiene.py` | nothing identifying/secret/generated/huge in what git would commit (docs/publishing.md) | git |
| `tests/test_app.py` | close-confirmation handler, clipboard dispatch (pywebview mocked) | stdlib |
| `tests/test_ui_smoke.py` | page renders, no JS errors | Chrome/Edge |
| `tests/test_ui_interactive.py` + `tests/cdp.py` | user flows: rule autocomplete, verdicts, comparison/badges, pills, snippet, delete scan/repo (stubbed `confirm`), update-check toasts (GitHub mocked), build-command fields, git bar, folder browser | Chrome + POSIX |
When you add scan behaviour: extend `fake_codeql.py` (new env switch) and `ScanPipeline`, then do the one real CLI run from §B4 — the fake proves *our* command lines and bookkeeping, not CodeQL's behaviour.

### B3. UI verification
**Automated floor** — `tests/test_ui_smoke.py` (run by `check.py`): serves the page from a seeded temp data dir, loads it in headless Chrome/Edge (`--dump-dom`), asserts the rendered repo, scan label, rule and Run-scan button exist and that the console has no `Uncaught`/`is not defined` errors. Skipped without a browser (`CHROME_BIN` overrides discovery); runs on Windows too (plain `--dump-dom`, no pipe). Mutation-checked: an injected `undefinedFunctionCall()` or a missing token substitution makes it fail. It cannot see layout, colour or interaction.
**Interactive tests** — `tests/test_ui_interactive.py` drives a real headless Chrome/Edge like a user through `tests/cdp.py` (a ~150-line Chrome DevTools Protocol client over `--remote-debugging-pipe`, standard library only, **macOS/Linux only**): type a rule, ArrowDown + Enter, read the red/green/yellow verdict, the "new" badges and the comparison summary, severity pills, expanding an alert (snippet loads). Mutation-checked: showing a not-evaluated rule as green, or dropping the badge, each fail exactly one test. Reuse `Browser`/`Page` (`type_into`, `press`, `click`, `wait_for`, `text`, `js_errors`, `screenshot`) for new UI tests, and for screenshots while developing: `page.screenshot("/tmp/x.png")` then look at it (do both light and `Browser.open(..., dark=True)`).
**Manual recipe** (macOS, verified 2026-12-18) for anything visual or interactive that those do not cover:
```sh
T=$(mktemp -d)
CODEQL_VALIDATOR_HOME=$T CODEQL_VALIDATOR_DATA=$T python3 server.py --port 8799 --no-browser & SP=$!
sleep 1.5
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --disable-gpu --hide-scrollbars \
  --window-size=1320,880 --virtual-time-budget=4000 --screenshot=$T/shot.png http://127.0.0.1:8799/
kill $SP        # then open $T/shot.png
```
- To exercise states that need data (alerts, verdicts), populate `$T/config.json` and `$T/scans/<repo>/<scan>/` with the same shape as `tests/test_server.py::add_scan` before starting, or use `puppeteer-core` with `executablePath` = Chrome to click through (this is what was done in 2026-12; the scripts were temporary and not kept — recreate as needed, and consider committing them under `tests/ui/`).
- Check: no console errors, light **and** dark (`--force-dark-mode`), width 960 (min) and 1320, scrollbar visible, no emoji icons, every dynamic string passes through `esc()`.
- Chrome ≠ the real web view (WKWebView / WebView2). Anything involving clipboard, folder picker, window chrome or drag must be eyeballed in the real window — say so if you couldn't.

### B4. End-to-end scan check (when scanning, CLI discovery or SARIF parsing changes)
1. Temp data dir as above (`CODEQL_VALIDATOR_HOME` so the temp dir also gets its own CLI: `python3 server.py --bootstrap system` copies the installed CodeQL; or point at the real `data/cli` by symlink — **read-only use**).
2. Pick a small repo; register via `POST /api/repos` (token from the served `index.html`), `POST /api/scan` with `languages:["javascript-typescript","actions"]`, poll `/api/job` until `succeeded`, then `GET /api/results`.
3. Confirm: meta has branch/commit, SARIF exists, DB dir is gone, rule counts plausible, repo working tree unchanged (`git status` identical before/after).
4. Java/Kotlin only on explicit request (needs JDK/Gradle, minutes).

### B5. Releasing
- **macOS**: bump `VERSION` → `./build_dmg.sh` (needs Chrome for the icon; falls back to no icon) → mount the DMG, copy the app out, run it with `CODEQL_VALIDATOR_HOME=$(mktemp -d)`, open `/`, run a quick scan.
- **Windows**: on a Windows PC with Python ≥ 3.11.4: `build_exe.bat` → run `dist\CodeQL Validator\CodeQL Validator.exe` → run the installer on a clean user profile. Checklist for the first-ever Windows build is in [backlog.md](backlog.md) §Unverified.
- Both are unsigned/un-notarized by design (see requirements D3/D4). Don't claim a release is "tested" if the artifact itself was not launched.

### B6. Working agreements with the owner
- Short requests are normal: fill gaps with the existing design, don't ask for context that is in these docs.
- Ask before: committing/pushing, deleting anything under `data/`, restarting the owner's running client (kills a scan), long Gradle scans, adding dependencies.
- The owner reads English UI and writes in English or Chinese; reply in the language of the message. Docs and code comments stay English.
- Prefer showing results over describing them (screenshots, counts, exact commands run).
