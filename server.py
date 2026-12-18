#!/usr/bin/env python3
"""CodeQL Validator - local web client around the CodeQL CLI.

Register a local repository, run a CodeQL scan, and filter the results by rule so a developer can
check that the alert they fixed is gone. Python standard library only.

    python3 server.py [--port 8765] [--no-browser] [--update]
"""
import argparse
import fnmatch
import hashlib
import json
import ntpath
import os
import platform
import re
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import threading
import time
import traceback
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

FROZEN = getattr(sys, "frozen", False)          # running as the packaged app (.app / .exe)
IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
ROOT = Path(sys._MEIPASS) if FROZEN else Path(__file__).resolve().parent
CODEQL_EXE = "codeql.exe" if IS_WIN else "codeql"


def app_data_dir():
    """Per-user data folder of the packaged app (outside the read-only app bundle / install folder)."""
    if IS_WIN:
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "CodeQL Validator"
    if IS_MAC:
        return Path.home() / "Library" / "Application Support" / "CodeQL Validator"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "codeql-validator"


DATA = Path(os.environ["CODEQL_VALIDATOR_HOME"]).expanduser() if os.environ.get("CODEQL_VALIDATOR_HOME") else (
    app_data_dir() if FROZEN else ROOT / "data")
CLI_DIR = DATA / "cli"
# Repositories, settings and scan results. CODEQL_VALIDATOR_DATA moves them (tests use a throw-away folder so they can never touch real data).
USER_DATA = Path(os.environ.get("CODEQL_VALIDATOR_DATA", DATA)).expanduser()
SCANS_DIR = USER_DATA / "scans"
CONFIG_FILE = USER_DATA / "config.json"
COMMON_CACHE = DATA / "codeql-cache"   # query packs downloaded for scans live here, not in ~/.codeql
STATIC = ROOT / "static"
TOKEN = secrets.token_urlsafe(24)
USER_AGENT = "codeql-validator"
BUNDLE_REPO = "github/codeql-action"

DEFAULT_CONFIG = {
    "repos": [],
    "auto_check": True,           # check GitHub for a newer CodeQL release
    "check_interval_hours": 12,
    "check_before_scan": True,
    "auto_install": False,        # install the update automatically (managed bundle only)
}

# language -> (query pack, suite language prefix, needs a build command)
LANGUAGES = {
    "java-kotlin": ("codeql/java-queries", "java", True),
    "javascript-typescript": ("codeql/javascript-queries", "javascript", False),
    "c-cpp": ("codeql/cpp-queries", "cpp", False),
    "actions": ("codeql/actions-queries", "actions", False),
    "python": ("codeql/python-queries", "python", False),
    "csharp": ("codeql/csharp-queries", "csharp", True),
    "go": ("codeql/go-queries", "go", False),
    "ruby": ("codeql/ruby-queries", "ruby", False),
    "swift": ("codeql/swift-queries", "swift", True),
}
BUILD_LANGUAGES = [l for l, (_pack, _suite, needs_build) in LANGUAGES.items() if needs_build and l != "java-kotlin"]   # swift, csharp: scanned only with a command
SUITES = ["code-scanning", "security-extended", "security-and-quality"]
DEFAULT_EXCLUDES = ["**/build/**", "**/.codeql/**", "**/node_modules/**", "**/.gradle/**"]
SEVERITY_ORDER = ["critical", "high", "medium", "low", "error", "warning", "note"]

lock = threading.RLock()
ENV_READY = threading.Event()   # cleared while the packaged app imports the login-shell environment
ENV_READY.set()
state = {"latest": None, "latest_checked": 0.0, "latest_error": None}


# ─── config ──────────────────────────────────────────────────────────────────
def load_config():
    with lock:
        cfg = dict(DEFAULT_CONFIG)
        if CONFIG_FILE.exists():
            try:
                cfg.update(json.loads(CONFIG_FILE.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                pass
        return cfg


def save_config(cfg):
    with lock:
        USER_DATA.mkdir(parents=True, exist_ok=True)
        tmp = CONFIG_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        tmp.replace(CONFIG_FILE)


def list_drives():
    if hasattr(os, "listdrives"):                            # Python 3.12+ on Windows
        return sorted(os.listdrives())
    return [f"{c}:\\" for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if os.path.exists(f"{c}:\\")]


def find_repo(cfg, repo_id):
    return next((r for r in cfg["repos"] if r["id"] == repo_id), None)


# ─── CodeQL CLI discovery ────────────────────────────────────────────────────
def managed_bin():
    p = CLI_DIR / "current" / "codeql" / CODEQL_EXE
    return str(p) if p.exists() else None


def system_bin():
    found = shutil.which("codeql")
    if found:
        return found
    # GUI apps have a minimal PATH, so also look in the usual install locations
    if IS_WIN:
        roots = [os.environ.get(v) for v in ("USERPROFILE", "ProgramFiles", "SystemDrive")]
        cands = [str(Path(r) / "codeql" / "codeql.exe") for r in roots if r] + [r"C:\codeql\codeql.exe", r"C:\tools\codeql\codeql.exe"]
    else:
        cands = ["/opt/homebrew/bin/codeql", "/usr/local/bin/codeql", str(Path.home() / "codeql" / "codeql")]
    for cand in cands:
        if os.access(cand, os.X_OK):
            return cand
    return None


def codeql_bin():
    return managed_bin() or system_bin()


_version_cache = {}


def cli_version(binary):
    if not binary:
        return None
    key = (binary, os.path.getmtime(os.path.realpath(binary)))
    if key not in _version_cache:
        try:
            out = subprocess.run([binary, "version", "--format=json"], capture_output=True, text=True, timeout=60, **NOWIN)
            _version_cache[key] = json.loads(out.stdout)["version"]
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            _version_cache[key] = None
    return _version_cache[key]


def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or ""))[:3]


def cli_info():
    mb, sb = managed_bin(), system_bin()
    binary = mb or sb
    real = os.path.realpath(binary) if binary else None
    if mb:
        source, updater = "managed", "download"
    elif sb and "/Caskroom/codeql/" in (real or "") and shutil.which("brew"):
        source, updater = "homebrew", "brew"
    elif sb:
        source, updater = "system", None
    else:
        source, updater = "none", "download"
    version = cli_version(binary)
    latest = state["latest"]
    return {
        "source": source, "path": real, "version": version, "updater": updater,
        "latest": latest["version"] if latest else None,
        "latest_published": latest["published"] if latest else None,
        "latest_error": state["latest_error"],
        "checked_at": state["latest_checked"] or None,
        "update_available": bool(latest and version and vtuple(latest["version"]) > vtuple(version)),
        "managed_version": cli_version(mb) if mb else None,
        "system_version": cli_version(sb) if sb else None,
        "asset": latest["asset"]["name"] if latest and latest.get("asset") else None,
        "asset_mb": round(latest["asset"]["size"] / 1048576) if latest and latest.get("asset") else None,
    }


# ─── GitHub release check ────────────────────────────────────────────────────
def gh_token():
    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if tok:
        return tok
    if shutil.which("gh"):
        try:
            out = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=10, **NOWIN)
            return out.stdout.strip() or None
        except (OSError, subprocess.SubprocessError):
            return None
    return None


def bundle_asset_name():
    system, machine = platform.system(), platform.machine().lower()
    if system == "Darwin":
        return "codeql-bundle-osx64.tar.gz"          # universal macOS bundle
    if system == "Linux":
        return "codeql-bundle-linux-arm64.tar.gz" if machine in ("arm64", "aarch64") else "codeql-bundle-linux64.tar.gz"
    if system == "Windows":
        return "codeql-bundle-win64.tar.gz"
    return None


def check_latest():
    """Query GitHub for the latest CodeQL bundle release and cache it."""
    headers = {"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT}
    tok = gh_token()
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    try:
        req = urllib.request.Request(f"https://api.github.com/repos/{BUNDLE_REPO}/releases/latest", headers=headers)
        with urllib.request.urlopen(req, timeout=30) as resp:
            rel = json.load(resp)
        m = re.search(r"v?(\d+\.\d+\.\d+)", rel.get("tag_name", ""))
        if not m:
            raise ValueError(f"unexpected release tag {rel.get('tag_name')!r}")
        name = bundle_asset_name()
        asset = next((a for a in rel.get("assets", []) if a["name"] == name), None)
        state["latest"] = {"version": m.group(1), "tag": rel["tag_name"], "published": rel.get("published_at"), "asset": asset}
        state["latest_error"] = None
    except (OSError, ValueError, urllib.error.URLError) as e:
        state["latest_error"] = str(e)
    state["latest_checked"] = time.time()
    return cli_info()


# ─── file helpers ────────────────────────────────────────────────────────────
def long_path(path):
    """Windows: extended-length form (\\\\?\\C:\\...) so paths over 260 characters (CodeQL bundle, Gradle output) work. Unchanged elsewhere."""
    p = str(path)
    if not IS_WIN or p.startswith("\\\\?\\"):
        return p
    if p.startswith("\\\\"):                      # UNC share
        return "\\\\?\\UNC\\" + p[2:]
    return "\\\\?\\" + ntpath.abspath(p)


def _force_remove(func, path, _exc):
    """rmtree error hook: clear read-only attributes (Windows build output) / a read-only parent (POSIX) and retry once."""
    for target in (path, os.path.dirname(path)):
        try:
            os.chmod(target, stat.S_IRWXU)
        except OSError:
            pass
    try:
        func(path)
    except FileNotFoundError:
        pass


def rmtree(path, strict=False):
    """Remove a directory tree. strict=False: best effort (temporary data). strict=True: raise OSError if anything stays (user-visible deletes)."""
    p = long_path(path)
    if not os.path.lexists(p):
        return
    hook = {"onexc": _force_remove} if sys.version_info >= (3, 12) else {"onerror": _force_remove}
    try:
        shutil.rmtree(p, **hook)
    except OSError:
        if strict:
            raise
        return
    if strict and os.path.lexists(p):
        raise OSError(f"Could not remove {path}")


# ─── jobs ────────────────────────────────────────────────────────────────────
class Job:
    def __init__(self, kind, title):
        self.id = secrets.token_hex(4)
        self.kind, self.title = kind, title
        self.status = "running"
        self.lines = []
        self.cancelled = False
        self.proc = None
        self.started = time.time()
        self.finished = None
        self.scan_id = None
        self.repo_id = None

    def log(self, text):
        with lock:
            for line in str(text).splitlines() or [""]:
                self.lines.append(line)

    def view(self, since=0):
        with lock:
            return {"id": self.id, "kind": self.kind, "title": self.title, "status": self.status,
                    "lines": self.lines[since:], "next": len(self.lines), "started": self.started,
                    "finished": self.finished, "scan_id": self.scan_id, "repo_id": self.repo_id}


current_job = None


def start_job(kind, title, target):
    global current_job
    with lock:
        if current_job and current_job.status == "running":
            raise RuntimeError("Another job is running: " + current_job.title)
        job = Job(kind, title)
        current_job = job

    def runner():
        try:
            target(job)
            if job.status == "running":
                job.status = "cancelled" if job.cancelled else "succeeded"
        except Exception as e:  # noqa: BLE001 - report any failure in the job log
            job.log(f"ERROR: {e}")
            job.status = "cancelled" if job.cancelled else "failed"
        job.finished = time.time()
    threading.Thread(target=runner, daemon=True).start()
    return job


NOWIN = {"creationflags": subprocess.CREATE_NO_WINDOW} if IS_WIN else {}
# own process group, so cancelling stops the whole build tree; no console window flashing up on Windows
POPEN_FLAGS = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW} if IS_WIN
               else {"start_new_session": True})


def run_cmd(job, argv, cwd=None, shell=False):
    job.log("$ " + (argv if shell else " ".join(argv)))
    proc = subprocess.Popen(argv, cwd=cwd, shell=shell, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace", **POPEN_FLAGS)
    job.proc = proc
    for line in proc.stdout:
        job.log(line.rstrip("\n"))
        if job.cancelled:
            break
    if job.cancelled:
        kill_proc(proc)
        try:
            proc.wait(timeout=10)                        # reap it: an unreaped child stays a zombie until the app exits
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        job.proc = None
        raise RuntimeError("cancelled")
    rc = proc.wait()
    job.proc = None
    if rc != 0:
        raise RuntimeError(f"command failed with exit code {rc}")


def kill_proc(proc):
    try:
        if IS_WIN:   # kill the whole process tree (gradle, java, codeql extractors ...)
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except (OSError, ProcessLookupError):
        pass


def job_running():
    with lock:
        return bool(current_job and current_job.status == "running")


def cancel_job():
    with lock:
        job = current_job
    if job and job.status == "running":
        job.cancelled = True
        if job.proc:
            kill_proc(job.proc)
        return True
    return False


# ─── CodeQL installation / update ────────────────────────────────────────────
def set_current(version):
    """Point CLI_DIR/current at CLI_DIR/<version>: a symlink, or a directory junction on Windows (no admin rights needed)."""
    link = CLI_DIR / "current"
    if link.is_symlink():
        link.unlink()
    elif link.exists():
        if IS_WIN:
            os.rmdir(link)       # junction: removes the link, not the target
        else:
            link.unlink()
    if IS_WIN:
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(CLI_DIR / version)], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("Could not create the 'current' junction: " + (r.stdout + r.stderr).strip())
    else:
        link.symlink_to(version)


def real_version_dirs():
    return [p for p in CLI_DIR.iterdir() if p.is_dir() and not p.is_symlink() and not (IS_WIN and getattr(os.path, "isjunction", lambda _: False)(p))
            and re.fullmatch(r"\d+\.\d+\.\d+", p.name)]


def install_bundle(job):
    info = state["latest"]
    if not info or not info.get("asset"):
        raise RuntimeError("No downloadable CodeQL bundle found for this platform. Run 'Check now' first.")
    asset, version = info["asset"], info["version"]
    CLI_DIR.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(CLI_DIR).free
    need = asset["size"] * 5   # archive + extracted bundle (~3.5x the archive)
    if free < need:
        raise RuntimeError(f"Not enough free disk space: {free // 2**30} GB free, about {need // 2**30} GB needed to download and extract the bundle.")
    archive = CLI_DIR / f"{asset['name']}.part"
    job.log(f"Downloading CodeQL bundle {version} ({asset['size'] // 1048576} MB) ...")
    req = urllib.request.Request(asset["browser_download_url"], headers={"User-Agent": USER_AGENT})
    sha, done, last = hashlib.sha256(), 0, -1
    with urllib.request.urlopen(req, timeout=60) as resp, open(archive, "wb") as out:
        while True:
            if job.cancelled:
                raise RuntimeError("cancelled")
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            out.write(chunk)
            sha.update(chunk)
            done += len(chunk)
            pct = int(done * 100 / asset["size"])
            if pct // 5 != last // 5:
                job.log(f"  downloaded {pct}%")
                last = pct
    digest = (asset.get("digest") or "").removeprefix("sha256:")
    if digest and sha.hexdigest() != digest:
        archive.unlink(missing_ok=True)
        raise RuntimeError("Checksum mismatch, download discarded.")
    job.log("Checksum OK. Extracting ...")
    target = CLI_DIR / version
    tmp = CLI_DIR / (version + ".tmp")
    rmtree(tmp)
    tmp.mkdir()
    with tarfile.open(archive) as tar:
        # long_path: the bundle has paths longer than the 260 characters Windows allows by default
        tar.extractall(long_path(tmp), filter="data")
    archive.unlink(missing_ok=True)
    rmtree(target)
    tmp.rename(target)
    set_current(target.name)
    installed = sorted(real_version_dirs(), key=lambda p: vtuple(p.name))
    for old in installed[:-2]:  # keep the new and the previous bundle
        rmtree(old)
    _version_cache.clear()
    job.log(f"CodeQL {version} installed: {cli_version(managed_bin())}")


def clone_tree(src, dst):
    """Copy a directory; uses APFS clones (cp -c) on macOS so it takes almost no extra disk space."""
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if IS_MAC:
        if subprocess.run(["cp", "-c", "-R", str(src), str(dst)], capture_output=True).returncode == 0:
            return
        rmtree(dst)
    shutil.copytree(src, dst, symlinks=True)


def bootstrap_from_system(log=print):
    """Make the tool self-contained by copying the installed CodeQL CLI and its query packs into data/."""
    sb = system_bin()
    if not sb:
        raise RuntimeError("No system CodeQL CLI to copy.")
    src = Path(os.path.realpath(sb)).parent
    version = cli_version(sb)
    target = CLI_DIR / version / "codeql"
    log(f"Copying CodeQL {version} from {src} ...")
    rmtree(CLI_DIR / version)
    clone_tree(src, target)
    set_current(version)
    packs = Path.home() / ".codeql" / "packages"
    if packs.is_dir() and not (COMMON_CACHE / "packages").exists():
        log("Copying downloaded query packs ...")
        clone_tree(packs, COMMON_CACHE / "packages")
    _version_cache.clear()
    log(f"Built-in CodeQL ready: {cli_version(managed_bin())} at {managed_bin()}")


def update_cli(job):
    info = cli_info()
    if info["updater"] == "brew":
        job.log("Updating CodeQL via Homebrew ...")
        run_cmd(job, ["brew", "upgrade", "--cask", "codeql"])
        _version_cache.clear()
    elif info["updater"] == "download":
        install_bundle(job)
    else:
        raise RuntimeError("This CodeQL installation cannot be updated from here. Update it manually or install the managed bundle.")
    check_latest()


def auto_check_loop():
    while True:
        cfg = load_config()
        if cfg["auto_check"]:
            info = check_latest()
            if cfg["auto_install"] and info["update_available"] and info["updater"]:
                try:
                    start_job("cli-update", "Update CodeQL CLI", update_cli)
                except RuntimeError:
                    pass
        time.sleep(max(1, cfg["check_interval_hours"]) * 3600)


# ─── repositories ────────────────────────────────────────────────────────────
SKIP_DIRS = {".git", "build", "node_modules", ".gradle", ".idea", "data", ".codeql", "Pods", "venv", ".venv", "__pycache__"}
EXT_LANG = {".js": "javascript-typescript", ".jsx": "javascript-typescript", ".ts": "javascript-typescript", ".tsx": "javascript-typescript",
            ".c": "c-cpp", ".cc": "c-cpp", ".cpp": "c-cpp", ".h": "c-cpp", ".hpp": "c-cpp",
            ".py": "python", ".go": "go", ".rb": "ruby", ".swift": "swift", ".cs": "csharp",
            ".java": "java-kotlin", ".kt": "java-kotlin"}


def detect_repo(path):
    root = Path(path).expanduser()
    if not root.is_dir():
        raise ValueError("Not a directory: " + str(path))
    langs, seen = set(), 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            seen += 1
            lang = EXT_LANG.get(os.path.splitext(fn)[1].lower())
            if lang:
                langs.add(lang)
        if seen > 40000:
            break
    wf = root / ".github" / "workflows"
    workflows = sorted(wf.glob("*.y*ml")) if wf.is_dir() else []
    if workflows:
        langs.add("actions")
    build, suite = "", "security-extended"
    ci_langs = set()
    for w in workflows:
        text = w.read_text(encoding="utf-8", errors="replace")
        if "codeql" not in text.lower():
            continue
        ci_langs.update(l for l in re.findall(r"^\s*-?\s*language:\s*([\w\-]+)", text, re.M) if l in LANGUAGES)
        m = re.search(r"^\s*queries:\s*([\w,\-./ ]+)$", text, re.M)
        if m:
            first = m.group(1).split(",")[0].strip()
            if first in SUITES:
                suite = first
        m = re.search(r"^[ \t]*(?:-[ \t]+)?(?:run:[ \t]*)?(\./gradlew\b[^\n]*)$", text, re.M)
        if m:
            build = m.group(1).strip()
    build = normalize_build_command(build)
    if "java-kotlin" in langs and not build and ((root / "gradlew").exists() or (root / "gradlew.bat").exists()):
        build = ("gradlew.bat" if IS_WIN else "./gradlew") + " --no-daemon --no-build-cache clean assembleDebug"
    # What CI scans is what GitHub shows, so it is the default; other languages found in the tree are only offered.
    selected = ci_langs or langs
    return {"languages": sorted(selected), "also_detected": sorted(langs - selected), "java_build_command": build, "suite": suite,
            "name": root.name, "is_git": (root / ".git").exists()}


def normalize_build_command(cmd):
    """Trim; on Windows cmd.exe cannot run ./gradlew, so a leading `./gradlew` / `.\\gradlew` / `gradlew` becomes `gradlew.bat`."""
    cmd = (cmd or "").strip()
    if IS_WIN:
        cmd = re.sub(r"^(?:\./|\.\\)?gradlew(?=\s|$)", "gradlew.bat", cmd)
    return cmd


def sanitize_repo(body, existing=None):
    path = str(Path(body["path"]).expanduser())
    if not Path(path).is_dir():
        raise ValueError("Path is not a directory: " + path)
    langs = [l for l in body.get("languages", []) if l in LANGUAGES]
    if not langs:
        raise ValueError("Select at least one language.")
    suite = body.get("suite", "security-extended")
    if suite not in SUITES:
        raise ValueError("Unknown suite " + suite)
    return {
        "id": existing["id"] if existing else secrets.token_hex(4),
        "name": (body.get("name") or Path(path).name).strip(),
        "path": path, "languages": langs, "suite": suite,
        "java_build_command": (body.get("java_build_command") or "").strip(),
        "build_commands": {l: c.strip() for l, c in (body.get("build_commands") or {}).items() if l in BUILD_LANGUAGES and isinstance(c, str) and c.strip()},
        "excludes": [e.strip() for e in body.get("excludes", DEFAULT_EXCLUDES) if e.strip()],
    }


# ─── scanning ────────────────────────────────────────────────────────────────
def scan_dir(repo_id, scan_id):
    return SCANS_DIR / repo_id / scan_id


def git_info(path):
    """Read-only snapshot of the checked-out branch/commit; never changes the repository."""
    def git(*args):
        try:
            out = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True, timeout=30, **NOWIN)
            return out.stdout.rstrip("\n") if out.returncode == 0 else None
        except (OSError, subprocess.SubprocessError):
            return None
    sha = (git("rev-parse", "--short", "HEAD") or "").strip()
    if not sha:
        return {"is_git": False}
    branch = (git("rev-parse", "--abbrev-ref", "HEAD") or "").strip()
    status = git("status", "--porcelain") or ""
    changed = [l for l in status.splitlines() if l.strip()]
    return {"is_git": True, "branch": None if branch == "HEAD" else branch, "detached": branch == "HEAD", "commit": sha,
            "subject": (git("log", "-1", "--format=%s") or "").strip(), "dirty_files": len(changed),
            "dirty_sample": [l[3:] for l in changed[:10]]}


def run_scan(job, repo, languages):
    if not ENV_READY.is_set():
        job.log("Loading your shell environment (PATH, JAVA_HOME …) ...")
        ENV_READY.wait(40)
    binary = codeql_bin()
    if not binary:
        raise RuntimeError("CodeQL CLI not found. Install it on the CodeQL tab.")
    cfg = load_config()
    if cfg["check_before_scan"]:
        info = check_latest() if time.time() - state["latest_checked"] > 3600 else cli_info()
        if info["update_available"]:
            if cfg["auto_install"] and info["updater"]:
                update_cli(job)
                binary = codeql_bin()
            else:
                job.log(f"NOTE: CodeQL {info['latest']} is available (installed {info['version']}). Update on the CodeQL tab for results identical to GitHub.")
    version = cli_version(binary)
    base = scan_id = time.strftime("%Y%m%d-%H%M%S")
    n = 1
    while scan_dir(repo["id"], scan_id).exists():           # two scans started within one second must not share a folder
        n += 1
        scan_id = f"{base}-{n}"
    out = scan_dir(repo["id"], scan_id)
    out.mkdir(parents=True)
    job.scan_id, job.repo_id = scan_id, repo["id"]
    meta = {"id": scan_id, "repo_id": repo["id"], "repo_name": repo["name"], "languages": languages, "suite": repo["suite"],
            "codeql_version": version, "started": time.time(), "finished": None, "status": "running", "errors": {}, "skipped": {},
            "git": git_info(repo["path"])}
    write_meta(out, meta)
    g = meta["git"]
    job.log(f"CodeQL {version} - scanning {repo['path']}")
    if g.get("is_git"):
        job.log(f"Branch: {g['branch'] or 'detached HEAD'} @ {g['commit']} ({g['subject']}); {g['dirty_files']} uncommitted file(s). The working tree is scanned as is; no branch is switched.")
    else:
        job.log("Not a git repository: scanning the folder as is.")
    ok = True
    for lang in languages:
        pack, suite_lang, needs_build = LANGUAGES[lang]
        db = out / f"db-{lang}"
        try:
            job.log(f"\n=== {lang}: create database ===")
            argv = [binary, "database", "create", str(db), f"--language={lang}", f"--source-root={repo['path']}", "--overwrite",
                    f"--common-caches={COMMON_CACHE}"]
            command = normalize_build_command(repo["java_build_command"] if lang == "java-kotlin" else (repo.get("build_commands") or {}).get(lang))
            if command:
                argv += ["--build-mode=manual", f"--command={command}"]
            elif needs_build and lang != "java-kotlin":
                # Swift/C# cannot be analysed without building (CodeQL rejects --build-mode=none for Swift): scan them only when the repository has a command.
                meta["skipped"][lang] = "needs a build command: set one for this language in the repository settings"
                job.log(f"SKIPPED {lang}: {meta['skipped'][lang]}")
                continue
            else:
                argv += ["--build-mode=none"]
            run_cmd(job, argv, cwd=repo["path"])
            job.log(f"\n=== {lang}: analyze ({repo['suite']}) ===")
            suite = f"{pack}:codeql-suites/{suite_lang}-{repo['suite']}.qls"
            run_cmd(job, [binary, "database", "analyze", str(db), suite, "--download", "--threads=0", f"--common-caches={COMMON_CACHE}",
                          "--format=sarif-latest", f"--output={out / (lang + '.sarif')}"], cwd=repo["path"])
        except RuntimeError as e:
            if job.cancelled:
                meta.update(status="cancelled", finished=time.time())
                write_meta(out, meta)
                raise
            ok = False
            meta["errors"][lang] = str(e)
            job.log(f"ERROR in {lang}: {e}")
        rmtree(db)  # databases are large; the SARIF is what we need
    end = git_info(repo["path"])
    if g.get("is_git") and (end.get("branch"), end.get("commit")) != (g.get("branch"), g.get("commit")):
        meta["git_changed_during_scan"] = {"branch": end.get("branch"), "commit": end.get("commit")}
        job.log(f"WARNING: the checked-out branch/commit changed during the scan ({g['branch']}@{g['commit']} -> {end.get('branch')}@{end.get('commit')}). Results may mix both; run the scan again.")
    if len(meta["skipped"]) == len(languages):
        ok = False
        meta["errors"]["scan"] = "every selected language was skipped"
    meta.update(status="succeeded" if ok else "failed", finished=time.time())
    write_meta(out, meta)
    if meta["skipped"]:
        job.log("\nNot scanned: " + ", ".join(meta["skipped"]))
    if not ok:
        raise RuntimeError("Nothing was scanned: every selected language was skipped." if "scan" in meta["errors"]
                           else "Some languages failed: " + ", ".join(meta["errors"]))
    job.log("\nScan finished.")


def write_meta(out, meta):
    (out / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")


def list_scans(repo_id):
    base = SCANS_DIR / repo_id
    scans = []
    if base.is_dir():
        for d in sorted(base.iterdir(), reverse=True):
            try:
                scans.append(json.loads((d / "meta.json").read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
    return scans


# ─── results ─────────────────────────────────────────────────────────────────
def glob_regex(pattern):
    p = re.escape(pattern).replace(r"\*\*/", "(?:.*/)?").replace(r"\*\*", ".*").replace(r"\*", "[^/]*")
    return re.compile("^" + p + "$")


def severity_of(props, level):
    try:
        score = float(props.get("security-severity"))
    except (TypeError, ValueError):
        score = None
    if score is not None:
        return ("critical" if score >= 9 else "high" if score >= 7 else "medium" if score >= 4 else "low"), score
    ps = props.get("problem.severity") or {"error": "error", "warning": "warning", "note": "note"}.get(level or "", "warning")
    return {"error": "error", "warning": "warning", "recommendation": "note", "note": "note"}.get(ps, "warning"), None


LINK_RE = re.compile(r"\[([^\]]*)\]\(\d+\)")


def parse_scan(repo, scan_id):
    """One scan's SARIF files → {scan, rules, results, excluded}. Each result carries an internal fingerprint `fp` (removed by load_results)."""
    out = scan_dir(repo["id"], scan_id)
    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
    excludes = [glob_regex(g) for g in repo.get("excludes", [])]
    rules, results, excluded = {}, [], 0
    for sarif in sorted(out.glob("*.sarif")):
        lang = sarif.stem
        data = json.loads(sarif.read_text(encoding="utf-8"))
        for run in data.get("runs", []):
            driver_rules = run.get("tool", {}).get("driver", {}).get("rules", [])
            for r in driver_rules:
                props = r.get("properties", {})
                sev, score = severity_of(props, r.get("defaultConfiguration", {}).get("level"))
                rules.setdefault(r["id"], {"id": r["id"], "name": r.get("shortDescription", {}).get("text") or r.get("name") or r["id"],
                                           "description": r.get("fullDescription", {}).get("text", ""), "severity": sev, "score": score,
                                           "tags": props.get("tags", []), "language": lang, "count": 0})
            for i, res in enumerate(run.get("results", [])):
                rule_id = res.get("ruleId") or (driver_rules[res["ruleIndex"]]["id"] if "ruleIndex" in res else "unknown")
                loc = (res.get("locations") or [{}])[0].get("physicalLocation", {})
                path = loc.get("artifactLocation", {}).get("uri", "")
                if any(rx.match(path) for rx in excludes):
                    excluded += 1
                    continue
                region = loc.get("region", {})
                rule = rules.get(rule_id) or rules.setdefault(rule_id, {"id": rule_id, "name": rule_id, "description": "", "severity": "warning",
                                                                       "score": None, "tags": [], "language": lang, "count": 0})
                rule["count"] += 1
                flow = []
                for cf in res.get("codeFlows", [])[:1]:
                    for tf in cf.get("threadFlows", [])[:1]:
                        for step in tf.get("locations", [])[:60]:
                            sl = step.get("location", {})
                            sp = sl.get("physicalLocation", {})
                            flow.append({"path": sp.get("artifactLocation", {}).get("uri", ""), "line": sp.get("region", {}).get("startLine"),
                                         "text": sl.get("message", {}).get("text", "")})
                fp = (res.get("partialFingerprints") or {}).get("primaryLocationLineHash")
                results.append({
                    "fp": f"{rule_id}|{path}|{fp or 'line:' + str(region.get('startLine'))}",   # stable when code above the alert moves
                    "id": f"{lang}-{i}", "rule": rule_id, "severity": rule["severity"], "score": rule["score"], "language": lang,
                    "message": LINK_RE.sub(r"\1", res.get("message", {}).get("text", "")),
                    "path": path, "line": region.get("startLine"), "end_line": region.get("endLine") or region.get("startLine"),
                    "column": region.get("startColumn"), "flow": flow,
                })
    rule_list = sorted(rules.values(), key=lambda r: (-r["count"], r["id"]))
    return {"scan": meta, "rules": rule_list, "results": results, "excluded": excluded, "result_languages": sorted(p.stem for p in out.glob("*.sarif"))}


def previous_scan_id(repo, scan_id):
    """The newest earlier scan of this repository that succeeded and left results; the baseline for a before/after comparison."""
    for meta in list_scans(repo["id"]):                       # newest first
        if meta["id"] < scan_id and meta.get("status") == "succeeded" and any(scan_dir(repo["id"], meta["id"]).glob("*.sarif")):
            return meta["id"]
    return None


def load_results(repo, scan_id, compare=False):
    """parse_scan plus, with compare=True, how this scan differs from the previous successful one (`compare`, and `new` on each alert).
    Only languages scanned in BOTH scans are compared, so a language that was not scanned before never shows up as new or fixed."""
    data = parse_scan(repo, scan_id)
    prev_id = previous_scan_id(repo, scan_id) if compare else None
    data["compare"] = None
    if prev_id:
        prev = parse_scan(repo, prev_id)
        common = set(data["result_languages"]) & set(prev["result_languages"])      # languages that actually produced a SARIF in both scans
        prev_fps = {r["fp"] for r in prev["results"] if r["language"] in common}
        cur_fps = {r["fp"] for r in data["results"] if r["language"] in common}
        fixed_by_rule = {}
        for r in prev["results"]:
            if r["language"] in common and r["fp"] not in cur_fps:
                fixed_by_rule[r["rule"]] = fixed_by_rule.get(r["rule"], 0) + 1
        prev_rules = {r["id"]: r["count"] for r in prev["rules"]}
        for r in data["results"]:
            r["new"] = r["language"] in common and r["fp"] not in prev_fps
        pm = prev["scan"]
        data["compare"] = {
            "scan_id": prev_id, "started": pm.get("started"), "git": pm.get("git"), "codeql_version": pm.get("codeql_version"),
            "same_codeql": pm.get("codeql_version") == data["scan"].get("codeql_version"),
            "fixed": sum(fixed_by_rule.values()), "new": sum(1 for r in data["results"] if r["new"]), "unchanged": len(cur_fps & prev_fps),
            "fixed_by_rule": fixed_by_rule,
            "rule_counts": {rid: prev_rules[rid] for rid in (r["id"] for r in data["rules"]) if rid in prev_rules},
        }
    for r in data["results"]:
        r.pop("fp", None)
    return data


def read_snippet(repo, rel, line, end_line, context=3):
    root = Path(repo["path"]).resolve()
    target = (root / rel).resolve()
    if root != target and root not in target.parents:
        raise ValueError("Path outside repository")
    if not target.is_file():
        return {"lines": [], "missing": True}
    lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    start = max(1, line - context)
    stop = min(len(lines), (end_line or line) + context)
    return {"lines": [{"n": n, "text": lines[n - 1], "hit": line <= n <= (end_line or line)} for n in range(start, stop + 1)], "missing": False}


# ─── "copy for AI" text ──────────────────────────────────────────────────────
FENCE_LANG = {".java": "java", ".kt": "kotlin", ".kts": "kotlin", ".js": "javascript", ".jsx": "jsx", ".ts": "typescript", ".tsx": "tsx",
              ".c": "c", ".cc": "cpp", ".cpp": "cpp", ".h": "cpp", ".hpp": "cpp", ".py": "python", ".yml": "yaml", ".yaml": "yaml",
              ".xml": "xml", ".gradle": "groovy", ".swift": "swift", ".go": "go", ".rb": "ruby", ".cs": "csharp"}
AI_MAX_ALERTS = 25


def code_block(repo, path, line, end, context, mark=True):
    try:
        snip = read_snippet(repo, path, line or 1, end or line or 1, context)
    except (ValueError, OSError):
        return None
    if snip["missing"] or not snip["lines"]:
        return None
    width = len(str(snip["lines"][-1]["n"]))
    body = "\n".join(f"{'>' if l['hit'] and mark else ' '}{str(l['n']).rjust(width)} | {l['text']}" for l in snip["lines"])
    lang = FENCE_LANG.get(os.path.splitext(path)[1].lower(), "")
    return f"```{lang}\n{body}\n```", snip["lines"][0]["n"], snip["lines"][-1]["n"]


def build_ai_text(repo, data, results):
    meta, rules = data["scan"], {r["id"]: r for r in data["rules"]}
    g = meta.get("git") or {}
    where = f"branch `{g.get('branch') or 'detached HEAD'}` at commit `{g.get('commit')}`" if g.get("is_git") else "a local working tree"
    dirty = f" ({g['dirty_files']} uncommitted files were included in the scan)" if g.get("dirty_files") else ""
    single = len(results) == 1
    out = [f"# CodeQL {'alert' if single else 'alerts'} to fix",
           "",
           f"Repository: `{repo['name']}` ({where}){dirty}",
           f"Scanner: CodeQL {meta.get('codeql_version')}, query suite `{meta.get('suite')}`, scanned {time.strftime('%Y-%m-%d %H:%M', time.localtime(meta.get('started', 0)))}",
           "",
           "## Task",
           f"Fix the CodeQL alert below:" if single else f"Fix the CodeQL alerts below. For each one:",
           "1. Read the reported code and confirm the problem on the real code path. If it is a false positive, say why and propose a justification for dismissing it instead of changing code.",
           "2. Explain the root cause briefly (source of the untrusted/sensitive value, the sink, and what is missing).",
           "3. Propose the smallest fix that removes the alert. Keep behaviour unchanged for valid inputs, follow the surrounding code style, and do not refactor unrelated code.",
           "4. Check other code paths that reach the same sink, including values loaded from storage (database, preferences, cache), not only fresh input.",
           "5. Show the change as a unified diff and say how to verify it (the rule id should no longer be reported by a CodeQL scan).",
           ""]
    for n, r in enumerate(results, 1):
        rule = rules.get(r["rule"], {})
        score = f" (security-severity {rule['score']})" if rule.get("score") is not None else ""
        out += [f"## {'Alert' if single else f'Alert {n} of {len(results)}'}: {rule.get('name') or r['rule']}", "",
                f"- Rule: `{r['rule']}`", f"- Severity: {r['severity']}{score}", f"- Language: {r['language']}",
                f"- Location: `{r['path']}:{r['line']}`" + (f" to line {r['end_line']}" if r.get("end_line") and r["end_line"] != r["line"] else "")]
        if rule.get("tags"):
            out.append("- Tags: " + ", ".join(f"`{t}`" for t in rule["tags"]))
        out += ["", "### What CodeQL reports", "", "> " + r["message"].replace("\n", "\n> "), ""]
        block = code_block(repo, r["path"], r["line"], r["end_line"], 8 if single else 5)
        if block:
            out += [f"### Code (`{r['path']}`, lines {block[1]}-{block[2]}; `>` marks the reported line)", "", block[0], ""]
        else:
            out += ["### Code", "", f"_The file `{r['path']}` was not found in the working tree._", ""]
        steps = r.get("flow") or []
        if len(steps) > 1:
            out += ["### Data flow (source to sink)", ""]
            seen = set()
            for i, st in enumerate(steps[:15], 1):
                out.append(f"{i}. `{st['path']}:{st['line']}` {st['text']}".rstrip())
                key = (st["path"], st["line"])
                if st["line"] and key not in seen:
                    seen.add(key)
                    cb = code_block(repo, st["path"], st["line"], st["line"], 0, mark=False)
                    if cb:
                        out.append("   " + cb[0].replace("\n", "\n   "))
            if len(steps) > 15:
                out.append(f"   _… {len(steps) - 15} more steps omitted_")
            out.append("")
        if rule.get("description"):
            out += ["### Why this rule matters", "", rule["description"].strip(), ""]
    return "\n".join(out).rstrip() + "\n"


# ─── HTTP ────────────────────────────────────────────────────────────────────
MAX_BODY = 2 * 1024 * 1024   # API bodies are small JSON documents


def log_error(text):
    """Append an unexpected server error to <data>/error.log (a packaged GUI app has no console)."""
    try:
        USER_DATA.mkdir(parents=True, exist_ok=True)
        f = USER_DATA / "error.log"
        if f.exists() and f.stat().st_size > 1 << 20:
            f.write_text("", encoding="utf-8")
        with open(f, "a", encoding="utf-8") as out:
            out.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text.rstrip() + "\n")
    except OSError:
        pass


class Handler(BaseHTTPRequestHandler):
    server_version = "CodeQLValidator/1.0"

    def log_message(self, fmt, *args):  # quiet
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def _host_ok(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        origin = self.headers.get("Origin")
        if host not in ("127.0.0.1", "localhost"):
            return False
        if origin and urlparse(origin).hostname not in ("127.0.0.1", "localhost"):
            return False
        return True

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")

    def do_PUT(self):
        self._handle("PUT")

    def do_DELETE(self):
        self._handle("DELETE")

    def _handle(self, method):
        if not self._host_ok():
            return self._send(403, {"error": "forbidden"})
        url = urlparse(self.path)
        if not url.path.startswith("/api/"):
            return self._static(url.path)
        if self.headers.get("X-Token") != TOKEN:
            return self._send(403, {"error": "bad token"})
        body = {}
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0:
            return self._send(400, {"error": "bad Content-Length"})
        if length > MAX_BODY:
            self.close_connection = True          # the oversized body is never read
            return self._send(413, {"error": "request body too large"})
        if length:
            try:
                body = json.loads(self.rfile.read(length))
            except ValueError:
                return self._send(400, {"error": "invalid JSON"})
        try:
            code, payload = route(method, url.path, parse_qs(url.query), body)
        except (ValueError, KeyError, RuntimeError, OSError) as e:
            code, payload = 400, {"error": str(e)}
        except Exception:  # noqa: BLE001 - a bug must reach the page as JSON and the log, not as a dropped connection
            log_error(f"{method} {url.path}\n{traceback.format_exc()}")
            code, payload = 500, {"error": "internal error"}
        self._send(code, payload)

    def _static(self, path):
        name = "index.html" if path in ("/", "") else path.lstrip("/")
        target = (STATIC / name).resolve()
        if STATIC.resolve() not in target.parents or not target.is_file():
            return self._send(404, {"error": "not found"})
        data = target.read_bytes()
        if name == "index.html":
            data = data.replace(b"{{TOKEN}}", TOKEN.encode())
        ctype = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}.get(target.suffix, "application/octet-stream")
        self._send(200, data, ctype)


def public_repo(r):
    return {**r, "scans": len(list_scans(r["id"]))}


def route(method, path, q, body):
    cfg = load_config()
    parts = path.strip("/").split("/")[1:]
    if parts == ["state"]:
        return 200, {"repos": [public_repo(r) for r in cfg["repos"]], "cli": cli_info(), "settings": {k: cfg[k] for k in DEFAULT_CONFIG if k != "repos"},
                     "languages": list(LANGUAGES), "build_languages": BUILD_LANGUAGES, "suites": SUITES, "default_excludes": DEFAULT_EXCLUDES,
                     "job": current_job.view(len(current_job.lines)) if current_job else None}
    if parts == ["settings"] and method == "PUT":
        for k in ("auto_check", "check_before_scan", "auto_install"):
            if k in body:
                cfg[k] = bool(body[k])
        if "check_interval_hours" in body:
            cfg["check_interval_hours"] = max(1, int(body["check_interval_hours"]))
        save_config(cfg)
        return 200, {"ok": True}
    if parts == ["detect"]:
        return 200, detect_repo(q.get("path", [""])[0])
    if parts == ["fs"]:
        raw = q.get("path", [""])[0]
        if IS_WIN and raw == "@drives":                      # "This PC": the list of drives
            return 200, {"path": "This PC", "parent": "", "dirs": list_drives(), "is_git": False, "drives": True}
        p = Path(raw or str(Path.home())).expanduser().resolve()
        dirs = sorted(d.name for d in p.iterdir() if d.is_dir() and not d.name.startswith(".")) if p.is_dir() else []
        parent = "@drives" if IS_WIN and p == p.parent else str(p.parent)
        return 200, {"path": str(p), "parent": parent, "dirs": dirs, "is_git": (p / ".git").exists()}
    if parts == ["repos"] and method == "POST":
        repo = sanitize_repo(body)
        cfg["repos"].append(repo)
        save_config(cfg)
        return 200, public_repo(repo)
    if len(parts) == 2 and parts[0] == "repos":
        repo = find_repo(cfg, parts[1])
        if not repo:
            return 404, {"error": "unknown repository"}
        if method == "PUT":
            new = sanitize_repo(body, repo)
            cfg["repos"][cfg["repos"].index(repo)] = new
            save_config(cfg)
            return 200, public_repo(new)
        if method == "DELETE":
            if current_job and current_job.status == "running" and current_job.repo_id == repo["id"]:
                return 409, {"error": "a scan is running for this repository; cancel it first"}
            cfg["repos"].remove(repo)
            save_config(cfg)
            rmtree(SCANS_DIR / repo["id"], strict=True)
            return 200, {"ok": True}
    if parts == ["scans"] and method == "DELETE":
        repo = find_repo(cfg, q.get("repo", [""])[0])
        scan_id = q.get("scan", [""])[0]
        if not repo:
            return 404, {"error": "unknown repository"}
        if not re.fullmatch(r"[\w\-]+", scan_id) or not scan_dir(repo["id"], scan_id).is_dir():
            return 404, {"error": "unknown scan"}
        if current_job and current_job.status == "running" and current_job.scan_id == scan_id:
            return 409, {"error": "this scan is still running; cancel it first"}
        rmtree(scan_dir(repo["id"], scan_id), strict=True)
        return 200, {"ok": True}
    if parts == ["scans"]:
        return 200, {"scans": list_scans(q.get("repo", [""])[0])}
    if parts == ["results"]:
        repo = find_repo(cfg, q.get("repo", [""])[0])
        if not repo:
            return 404, {"error": "unknown repository"}
        scan_id = q.get("scan", [""])[0]
        if not re.fullmatch(r"[\w\-]+", scan_id):
            return 400, {"error": "bad scan id"}
        return 200, load_results(repo, scan_id, compare=True)
    if parts == ["snippet"]:
        repo = find_repo(cfg, q.get("repo", [""])[0])
        if not repo:
            return 404, {"error": "unknown repository"}
        line = int(q.get("line", ["1"])[0])
        end = int(q.get("end", [str(line)])[0])
        return 200, read_snippet(repo, q.get("path", [""])[0], line, end)
    if parts == ["alert-text"] and method == "POST":
        repo = find_repo(cfg, body.get("repo_id", ""))
        scan_id = body.get("scan_id", "")
        if not repo or not re.fullmatch(r"[\w\-]+", scan_id):
            return 404, {"error": "unknown repository or scan"}
        data = load_results(repo, scan_id)
        wanted = set(body.get("ids", []))
        chosen = [r for r in data["results"] if r["id"] in wanted]
        if not chosen:
            return 400, {"error": "no alerts selected"}
        order = {i: n for n, i in enumerate(body.get("ids", []))}
        chosen.sort(key=lambda r: order.get(r["id"], 0))
        truncated = len(chosen) > AI_MAX_ALERTS
        return 200, {"text": build_ai_text(repo, data, chosen[:AI_MAX_ALERTS]), "count": min(len(chosen), AI_MAX_ALERTS), "truncated": truncated}
    if parts == ["scan"] and method == "POST":
        repo = find_repo(cfg, body.get("repo_id", ""))
        if not repo:
            return 404, {"error": "unknown repository"}
        langs = [l for l in body.get("languages") or repo["languages"] if l in repo["languages"]]
        job = start_job("scan", f"Scan {repo['name']}", lambda j: run_scan(j, repo, langs))
        return 200, job.view(0)
    if parts == ["job"]:
        if not current_job:
            return 200, {"job": None}
        return 200, current_job.view(int(q.get("since", ["0"])[0]))
    if parts == ["job", "cancel"] and method == "POST":
        return 200, {"cancelled": cancel_job()}
    if parts == ["cli", "check"] and method == "POST":
        return 200, check_latest()
    if parts == ["cli", "update"] and method == "POST":
        if not state["latest"]:
            check_latest()
        job = start_job("cli-update", "Update CodeQL CLI", update_cli)
        return 200, job.view(0)
    return 404, {"error": "not found"}


def make_server(port):
    """Create the HTTP server and start the background update checker."""
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=auto_check_loop, daemon=True).start()
    return httpd


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--update", action="store_true", help="check for a newer CodeQL release, install it, and exit")
    ap.add_argument("--bootstrap", choices=["system", "download"], help="install the built-in CodeQL CLI (copy the installed one, or download the bundle) and exit")
    args = ap.parse_args()
    DATA.mkdir(exist_ok=True)
    if args.bootstrap:
        if managed_bin():
            print("Built-in CodeQL already present:", cli_version(managed_bin()))
            return
        if args.bootstrap == "system":
            bootstrap_from_system()
        else:
            check_latest()
            job = start_job("cli-update", "Install CodeQL", install_bundle)
            last = 0
            while job.status == "running":
                time.sleep(2)
                print("\n".join(job.lines[last:]), flush=True)
                last = len(job.lines)
            print("\n".join(job.lines[last:]))
            sys.exit(0 if job.status == "succeeded" else 1)
        return
    if args.update:
        info = check_latest()
        print(f"installed: {info['version']} ({info['source']}), latest: {info['latest']}")
        if info["update_available"] and info["updater"]:
            job = start_job("cli-update", "Update CodeQL CLI", update_cli)
            while job.status == "running":
                time.sleep(1)
            print("\n".join(job.lines[-5:]))
            sys.exit(0 if job.status == "succeeded" else 1)
        print("Up to date." if not info["update_available"] else "Update available but cannot be installed automatically.")
        return
    httpd = make_server(args.port)
    url = f"http://127.0.0.1:{args.port}/"
    print(f"CodeQL Validator running at {url}  (Ctrl+C to stop)")
    if not args.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        cancel_job()


if __name__ == "__main__":
    main()
