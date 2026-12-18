#!/usr/bin/env python3
"""One command to check a change on macOS, Windows and Linux:  python3 check.py   (python check.py on Windows)

1. compiles the Python files   2. syntax-checks static/app.js (if node is installed)   3. runs tests/ in a throw-away data dir
Exit code 0 = everything that could be checked passed. It does NOT run a real CodeQL scan or open the window; see docs/engineering-method.md.
"""
import py_compile
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ok = True
for f in ("app.py", "server.py", "check.py"):
    try:
        py_compile.compile(str(ROOT / f), doraise=True, cfile=str(ROOT / "build" / "check-pyc" / (f + "c")))
        print(f"ok   compile {f}")
    except py_compile.PyCompileError as e:
        ok = False
        print(f"FAIL compile {f}\n{e}")
node = shutil.which("node")
if node:
    r = subprocess.run([node, "--check", str(ROOT / "static" / "app.js")], capture_output=True, text=True)
    print("ok   node --check static/app.js" if r.returncode == 0 else f"FAIL node --check static/app.js\n{r.stderr}")
    ok = ok and r.returncode == 0
else:
    print("skip node --check (node not installed)")
r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", str(ROOT / "tests"), "-t", str(ROOT)], cwd=ROOT)
ok = ok and r.returncode == 0
sys.exit(0 if ok else 1)
