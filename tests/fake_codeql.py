#!/usr/bin/env python3
"""A stand-in for the CodeQL CLI used by tests/test_scan_pipeline.py (POSIX). Behaviour is steered by environment variables:

FAKE_LOG          file; every invocation's argv is appended as one JSON line
FAKE_VERSION      version printed by `version` (default 9.9.9)
FAKE_SARIF_DIR    folder with <language>.sarif that `database analyze` copies to --output
FAKE_FAIL         comma separated languages whose `database create` fails (exit 2)
FAKE_SLEEP_CREATE seconds `database create` sleeps (for cancel tests)
FAKE_REPO + FAKE_SWITCH=<branch> | FAKE_DETACH=1   change the repo's checkout during `database analyze` (mid-scan branch switch)
"""
import json
import os
import shutil
import subprocess
import sys
import time

a = sys.argv[1:]
if os.environ.get("FAKE_LOG"):
    with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps(a) + "\n")


def opt(name):
    for x in a:
        if x.startswith(name + "="):
            return x.split("=", 1)[1]
    return None


if a[:1] == ["version"]:
    print(json.dumps({"version": os.environ.get("FAKE_VERSION", "9.9.9")}))
elif a[:2] == ["database", "create"]:
    lang = opt("--language")
    time.sleep(float(os.environ.get("FAKE_SLEEP_CREATE", "0")))
    if lang in [x for x in os.environ.get("FAKE_FAIL", "").split(",") if x]:
        print(f"fake codeql: cannot create a {lang} database")
        sys.exit(2)
    os.makedirs(a[2])
    print(f"fake codeql: created {a[2]}")
elif a[:2] == ["database", "analyze"]:
    lang = os.path.basename(a[2]).removeprefix("db-")
    repo = os.environ.get("FAKE_REPO")
    if os.environ.get("FAKE_SWITCH"):
        subprocess.run(["git", "checkout", "-q", "-b", os.environ["FAKE_SWITCH"]], cwd=repo, check=True)
    if os.environ.get("FAKE_DETACH"):
        subprocess.run(["git", "checkout", "-q", "--detach"], cwd=repo, check=True)
    src = os.path.join(os.environ["FAKE_SARIF_DIR"], lang + ".sarif")
    shutil.copy(src, opt("--output"))
    print(f"fake codeql: analyzed {lang}")
else:
    print("fake codeql: unsupported", a)
    sys.exit(3)
