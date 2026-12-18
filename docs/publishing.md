# Publishing to GitHub

Preparation state (2026-12-19): the public GitHub repository exists and is empty; this local repository has no commits yet. Review the initial contents before publishing the first commit.

## 1. Never commit these
| Path | Size now | Why | Protected by |
|---|---|---|---|
| `data/` | ~2.7 GB | **Your real data**: `config.json` (registered repositories, local paths, project names), `scans/` (SARIF with *code snippets of private repositories*), `cli/` (the CodeQL CLI, ~1 GB, whose licence forbids redistribution), `codeql-cache/`, `error.log`, `app-<port>.log/pid` | `.gitignore` `data/` |
| `dist/` | ~85 MB | Built installers and app bundles (`.dmg`, `.exe`, `.zip`, `.app`). Publish them as **GitHub Release assets**, not in git. Older builds also contain strings from before the clean-up below | `dist/`, `*.dmg`, `*.exe`, `*.zip` |
| `build/` | ~39 MB | PyInstaller work files, generated icons, `check-pyc` | `build/` |
| `.venv/`, `.venv-win/` | ~49 MB | Local Python environments | `.venv/`, `.venv-win/`, `venv/` |
| `__pycache__/`, `*.pyc`, `.DS_Store`, `*.spec`, `*.log`, `*.pid` | small | Generated / OS noise | `.gitignore` |
| `~/.claude/projects/*.jsonl` (outside the repo) | — | Session transcripts contain unrelated projects and company data. `docs/history/` was written *from* them but deliberately quotes none of that; never copy a transcript into the repo | not in the folder |
| `.claude/settings.local.json`, `.idea/`, `.vscode/` | — | Personal tool settings | `.gitignore` |
| Any real scan result, SARIF, screenshot or log from a private repository | — | Contains private code | keep them in `data/` or `/tmp` |

The intended initial commit contains the source, tests, docs, build scripts, workflow, and the root `LICENSE`; verify the staged file list before committing.

## 2. Identifiers that must not appear in committed files
The first scanned repository belonged to a company. Its **company, product and market names** (and its ticket ids, repository/class names, branch names) must not appear in code, docs, tests, fixtures or screenshots. Use generic examples (`shop-android`, `java/sensitive-log`, `src/A.java`).
Also keep out: your home-directory paths and user name, e-mail addresses, tokens and keys.

Enforced automatically by `tests/test_repo_hygiene.py` (part of `python3 check.py` and CI) on every file that git would commit:
- no forbidden project/company words (case-insensitive; the list is assembled from fragments in the test so the test file does not match itself),
- no personal absolute paths (`/Users/<name>/…`, `C:\Users\<name>\…`; `/Users/you/` and `C:\Users\you\` are accepted placeholders),
- no secret patterns (GitHub tokens, AWS keys, private-key blocks, Slack tokens),
- no file over 300 KB, and nothing generated (`data/ dist/ build/ .venv* __pycache__`, `*.pyc *.dmg *.exe *.spec *.pid *.log .DS_Store`).
If you must add a new forbidden word (another customer), add it to `FORBIDDEN_WORDS` in that test, split into fragments.
What it cannot know: names it was not told about. Skim `git add -An . && git diff --cached --stat` once before the first commit.

## 3. Before the first push — checklist
1. `python3.12 check.py` is green (includes the hygiene tests; CI uses Python 3.12).
2. `git add -An .` — the list contains only intended source files and nothing under `data/ dist/ build/ .venv/`.
3. **Commit identity**: use a public or GitHub `noreply` email if you do not want your personal email in the public commit history.
4. **License**: the project uses the MIT License in the root `LICENSE`. Third parties: `docs/skills/taste-skill/` is MIT (its `LICENSE` is kept next to it — keep that notice); `pywebview` is BSD-3; PyInstaller bundles are GPL-with-exception; the **CodeQL CLI is not part of this project** and must never be added (its licence forbids redistribution; the app downloads it on the user's machine).
5. `docs/history/` is included in the initial public commit; it is an archive of how the tool was requested and is not needed to build or use the tool.
6. Connect the local repository to the existing empty GitHub repository and push `main`. `.github/workflows/ci.yml` runs on the first push: it builds the Windows installer for the first time (backlog U1/U7), so expect to fix something.
7. Ship installers via **Releases** (`dist/CodeQL-Validator-<ver>.dmg`, `…-setup.exe`, `…-portable.zip`), noting that they are unsigned (README). Rebuild them after the clean-up so they do not carry the old placeholder text.

## 4. If something private was committed anyway
Deleting it in a later commit does **not** remove it from history. Before the first push, recreate or clean the local history. If already published, rewrite history (`git filter-repo` / recreate from a clean tree), force-push, and rotate any secret.
