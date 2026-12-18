# CodeQL Validator

**Confirm a CodeQL fix locally before you deliver it.** Register a repository, run the same CodeQL scan as CI, and filter the result by rule: if the rule shows no alert, your change works.

- Desktop app for **macOS** (DMG) and **Windows 10/11** (installer / portable zip) — a native window, not a browser tab.
- Results look like GitHub code scanning: severity, rule, `path:line`, snippet, data flow; rule autocomplete with a green / red / yellow verdict and a before/after comparison with your previous scan.
- Scans the checked-out branch as is (never switches branches) and records branch, commit and uncommitted files with every scan.
- Keeps CodeQL up to date (managed bundle or Homebrew), **Copy for AI** turns an alert into a ready-to-paste fix prompt.
- Developing it? Start with [AGENTS.md](AGENTS.md) and [docs/](docs/README.md). Change history: [CHANGELOG.md](CHANGELOG.md).

## Run from source (development)
Everything it needs lives in this folder:
`.venv` (window toolkit), `data/cli` (built-in CodeQL CLI), `data/codeql-cache` (query packs), `data/scans` (results).

```
./restart.sh              # stop a running client and open a fresh window (runs in the background; log: data/app-<port>.log); refuses while a scan runs, --force overrides
./run.sh                  # open the window in the foreground
./setup.sh                # (re)install the built-in dependencies; restart.sh/run.sh call it automatically on first use
./run.sh --update         # check for a newer CodeQL and install it, then exit (cron/launchd friendly)
```
First start: creates `.venv`, then makes CodeQL built-in by copying the installed CLI (APFS clone, no extra disk space) or, if none is installed, downloading the official bundle (~1.2 GB, needs ~6 GB free).

## Install as a normal Mac app
```
./build_dmg.sh            # -> dist/CodeQL-Validator-<version>.dmg  (open it, drag the app onto Applications)
```
The installed app keeps its data in `~/Library/Application Support/CodeQL Validator` and uses an installed CodeQL, or downloads the official bundle on first use (CodeQL dialog). The CodeQL CLI is not bundled because its license does not allow redistribution. The app is ad-hoc signed, not notarized: on another Mac, right-click → Open the first time (or `xattr -cr "/Applications/CodeQL Validator.app"`).

## Install on Windows
Windows 10/11 (x64): the same code runs there (data in `%LOCALAPPDATA%\CodeQL Validator`, CodeQL bundle `codeql-bundle-win64.tar.gz`, `codeql.exe` discovery, process-tree cancel via `taskkill`, `gradlew.bat` for the Java build command, Win32 clipboard).
```
build_exe.bat             # or: powershell -ExecutionPolicy Bypass -File .\build_exe.ps1
                          # -> dist\CodeQL-Validator-<version>-setup.exe      (installer, needs Inno Setup 6: winget install JRSoftware.InnoSetup)
                          # -> dist\CodeQL-Validator-<version>-portable.zip   (always built)
```
Needs Python 3.11.4+ on the build PC and the Edge WebView2 runtime on the target PC (preinstalled on Windows 10/11). The exe is unsigned: SmartScreen shows "More info → Run anyway" the first time. Build on Windows (PyInstaller does not cross-compile); there is no `run.sh` equivalent, for development create the environment once (`py -3 -m venv .venv-win` then `.venv-win\Scripts\pip install -r requirements.txt`) and run `.venv-win\Scripts\python app.py`.

> **Status:** the Windows port was written and unit-tested on macOS; the first real Windows build/run is still to be verified (checklist: [docs/backlog.md](docs/backlog.md), U1).

## Check that a fix worked
1. **Repositories** → *Add repository* → pick the folder → *Detect*. Languages, the query suite (`queries:` in `.github/workflows/codeql*.yml`) and the Java build command (the `./gradlew …` line of the CodeQL workflow) are filled in automatically; adjust if needed.
2. **Scan** → *Run scan*. Untick Java/Kotlin to scan only the quick no-build languages (JavaScript, C/C++, Actions). Swift and C# are scanned only if you enter a build command for them in the repository settings; otherwise they are skipped and shown as “not scanned”. Closing the window while a scan runs asks for confirmation.
3. **Results** → type the rule in the filter (autocomplete from every rule that ran, with its alert count), e.g. `java/sensitive-log`.
   - ✅ green banner: rule was evaluated, 0 alerts → fixed.
   - ❌ red banner: N alerts remain (click one for the code, message and data flow).
   - ⚠ yellow banner: the rule did not run in this scan (language not scanned) → not proof of a fix.
   - Every banner also says how many alerts the rule had in the **previous scan**, the summary shows “N fixed · N new · N unchanged” since then, and new alerts carry a **new** badge (only languages scanned both times are compared).

4. **Copy for AI** (per alert, or “Copy N for AI” for the filtered list, max 25) puts a Markdown prompt on the clipboard: scan context, a fix checklist, the code with the reported line marked, and the data flow.
5. The trash icons remove a repository (its folder is never touched) or the selected scan result; neither is allowed while a scan runs.

Alerts are shown like GitHub code scanning: severity (critical/high/medium/low from `security-severity`, otherwise error/warning/note), rule, `path:line`, message, snippet, data-flow steps. Filters: rule, severity, language, path, message. “Ignore paths” (default `**/build/**`, …) hide build output that GitHub never scans.

## Keeping CodeQL up to date
The **CodeQL CLI** tab shows the installed version and the latest release of `github/codeql-action` (the bundle GitHub code scanning uses).
- **Managed bundle** (recommended): *Install/Update* downloads `codeql-bundle-*.tar.gz` (~1.2 GB on macOS), verifies its SHA-256, switches to it and keeps the previous version.
- **Homebrew install**: *Update* runs `brew upgrade --cask codeql`.
- Any other install: shown, but updated manually.
- Query packs are fetched with `--download` on every scan, so queries stay current even with a plain CLI.
- Settings: check periodically (default every 12 h), check before every scan, optionally install automatically.

The tool uses the managed bundle if present, otherwise `codeql` from `PATH`.

## Notes
- Your repositories, settings and scan history are stored in `data/config.json` and `data/scans/` (override the folder with `CODEQL_VALIDATOR_DATA=/path`). Back them up before deleting `data/`.
- Databases are created in `data/` (not in your repository) and deleted after analysis; only the SARIF is kept. The Java/Kotlin build runs *in your repository* and writes its build output there, exactly like the CI build.
- Scan history, config and the downloaded CLI live in `data/` (git-ignored).
- The server binds to `127.0.0.1` only, requires a per-run token on every API call and rejects foreign `Host`/`Origin` headers, because a repository's build command is executed.
- Local results match GitHub only when the CodeQL version, suite and languages match CI; the CodeQL tab and scan log tell you if they do not.

## Development
```
python3 check.py          # compile + node --check + unit/API + headless-browser UI smoke tests (Windows: python check.py); uses a throw-away data folder
```
Architecture, API, requirements, engineering method and backlog: [docs/README.md](docs/README.md). AI agents: [AGENTS.md](AGENTS.md).
