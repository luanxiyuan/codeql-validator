# Original request and rebuild prompt

Both date from **2026-12-01** and are kept verbatim so the intent survives even if the code is rewritten: §1 is the owner's words, §2 was written by the agent from the owner's requests.
Where a later requirement contradicts or extends them, [../requirements.md](../requirements.md) wins.

## 1. The first request (owner, 2026-12-01; the local folder path is shortened)
> I want to build a client in this path <tools folder>/codeql-validator, which can help us to config a local repository, and use build-in CodeQL CLI to do scanning and provide the scanning result(can be the same format with github website), user can filter the result by the rule (best to have the automatch dropdown list in UI)
> The use case is that, after developer finish a change for a specific issue, they can use this tool to check if the issue is fixed by searching by rule. if a specific rule is not found that means the change works and they can deliver the change.
> Also need to find a way to trigger the update of CodeQL CLI, to make sure the scanning is always update to date.

## 2. Rebuild prompt (written by the agent at the owner's request, 2026-12-01 — "summarize the prompt I told you so I can use the same to ask AI to build this tool again")
This is a snapshot taken **before** the UI redesign, DMG, drawer/scrollbar/sidebar/severity-pill changes, *Copy for AI*, delete buttons, update-check feedback and Windows support. The additions are listed after the prompt.

````text
Build a desktop client tool at <tools folder>/codeql-validator.

## Purpose
Developers fix a CodeQL code-scanning alert, then use this tool to confirm the fix locally before delivering it:
run the same CodeQL scan as CI on a local repository, filter the result by rule, and if the rule has no alerts
the change works.

## Client, not a web page
- A native desktop window (no browser tab). Suggested: a small local HTTP server plus a UI served in a native
  webview window (for example Python standard library + pywebview, vanilla HTML/JS). Closing the window stops
  the app and any running scan.
- `restart.sh` stops a running instance and opens the client window in the background (the only option is
  `--port`; log and pid in data/). It must only kill its own processes, never an unrelated program on the port.
- Also `run.sh` (foreground), `setup.sh`, and `--update` / `--bootstrap` command-line modes.
- All dependencies are built in, inside the tool folder: a local Python venv, the CodeQL CLI with its query
  packs, and a query-pack cache. On first run, setup installs them automatically: copy the installed CodeQL
  (use APFS clones so it costs no extra disk) or download the official bundle if none is installed, after
  checking free disk space.

## Repositories
- Add repositories by picking a local folder (native folder dialog). A Detect button fills in:
  - languages: prefer those listed in the repo's CodeQL workflow matrix (.github/workflows/codeql*.yml);
    other languages found in the tree are only offered, unticked (for example Swift/Python files in a submodule);
  - the query suite from `queries:` in that workflow (default security-extended);
  - the Java/Kotlin build command from the workflow's `./gradlew …` line.
- Per repo: name, path, languages, suite, build command, ignore globs (default **/build/**, **/.codeql/**,
  **/node_modules/**, **/.gradle/**; GitHub does not scan build output).

## Scanning
- Run per language: `codeql database create` (build-mode none, or manual with the build command for
  Java/Kotlin), then `database analyze` with the suite, `--download`, SARIF output. Use a tool-local
  `--common-caches` folder. Keep databases outside the repo and delete them after analysis; keep the SARIF.
- Languages that cannot run without a build (Swift, C#) must be skipped with a clear note, not fail the scan.
- One job at a time, live streaming log, cancel button.
- Scan the currently checked-out working tree as is. NEVER switch or change the branch (only read-only git
  commands). Record in every scan: branch (or detached HEAD), commit sha and subject, number and sample of
  uncommitted files, and warn if the branch/commit changed while the scan ran.

## Results (same look as the GitHub code-scanning alert list)
- Each alert: severity (critical/high/medium/low from security-severity, else error/warning/note), rule name,
  rule id, path:line, message, code snippet with the line highlighted, data-flow steps, rule description, tags.
- Filters: rule (an autocomplete dropdown listing EVERY rule that ran, with its alert count, keyboard
  navigable), severity chips, language, path, message text.
- When a rule is selected show a verdict banner: green = rule was evaluated and has 0 alerts (fixed);
  red = N alerts remain; yellow = rule did not run in this scan (not proof of a fix).
- Show the scanned branch/commit and uncommitted-file warning above the list and in the scan history dropdown.
- Scan history per repository.

## Keeping CodeQL up to date
- A CodeQL CLI tab shows source, installed version, latest release of github/codeql-action, last check.
- Check periodically (default 12 h) and before every scan; buttons to check now and update; update via
  downloading the official bundle (verify its SHA-256, keep the previous version) or `brew upgrade --cask codeql`
  for a Homebrew install; optional automatic install; `--update` CLI flag for cron/launchd.
- Use a GitHub token from env or `gh auth token` for the API (avoids rate limits).

## Persistence
Repositories, settings and scan history persist across restarts (data/config.json, data/scans/). The storage
folder can be overridden by an environment variable. Tests must use a throw-away data folder and must NEVER
delete or overwrite the real data folder.

## Security
Bind to 127.0.0.1 only, require a per-run token on every API call, reject foreign Host/Origin headers, and
prevent path traversal in the file-snippet endpoint (the repo's build command is executed).

## Verification
Test end to end with a real scan of a repository using only quick no-build languages (do not run a Gradle build
unless asked), test restart behaviour (old process gone, new one serving, pid reuse safe), persistence across
restart, and the Swift-skip case. Say clearly what could not be verified (for example visual checks in a real
window). Write a README and keep the code dependency-light.
````

## 3. Requirements added after the snapshot (see requirements.md for the full, current list)
- Sidebar layout with repositories on the left and CodeQL status at the bottom; draggable sidebar (180–480 px, remembered); log drawer at 80 % of the main panel closing on outside click/Esc; always-visible scrollbars (2026-12-01).
- Severity filter as multi-select pills (2026-12-01); **Copy for AI** per alert and for the filtered list (2026-12-01).
- Installable macOS DMG (2026-12-01, rebuilt 2026-12-03).
- Remove repository / delete scan results; update-check outcome feedback (2026-12-03).
- Windows support + exe/installer build scripts (2026-12-18).
- Archive documentation for future AI-agent development (2026-12-18).
