"""run_scan end to end with a fake CodeQL CLI (tests/fake_codeql.py): command lines, skipping, failures, cancel, branch changes, ids.
POSIX only (the fake is a script with a shebang). The real CLI is exercised by the manual end-to-end recipe in docs/engineering-method.md §B4."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.test_server import TMP, make_repo, sarif_with, server

FAKE = str(Path(__file__).resolve().parent / "fake_codeql.py")


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args], capture_output=True, text=True, check=True).stdout.strip()


def wait(job, timeout=60):
    end = time.time() + timeout
    while job.status == "running" and time.time() < end:
        time.sleep(0.05)
    return job


@unittest.skipIf(sys.platform == "win32", "the fake CodeQL is a POSIX script")
class ScanPipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pipe-"))
        self.root = make_repo(self.tmp / "repo")
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "init")
        self.sarif_dir = self.tmp / "sarif"
        self.sarif_dir.mkdir()
        for lang, rule in (("java-kotlin", "java/sensitive-log"), ("javascript-typescript", "js/xss"), ("actions", "actions/x")):
            (self.sarif_dir / f"{lang}.sarif").write_text(json.dumps(sarif_with([(rule, "src/A.java", 3, "h1")], rules=(rule,))), encoding="utf-8")
        self.log = self.tmp / "calls.jsonl"
        env = {"FAKE_LOG": str(self.log), "FAKE_SARIF_DIR": str(self.sarif_dir), "FAKE_REPO": str(self.root)}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        for target, value in (("codeql_bin", lambda: FAKE), ("ENV_READY", server.ENV_READY)):
            m = mock.patch.object(server, target, value)
            m.start()
            self.addCleanup(m.stop)
        cfg = server.load_config()
        self.saved = cfg
        cfg = dict(cfg, check_before_scan=False)
        server.save_config(cfg)
        self.addCleanup(server.save_config, self.saved)
        self.repo = {"id": "pipe0001", "name": "pipe", "path": str(self.root), "languages": ["java-kotlin", "javascript-typescript"],
                     "suite": "security-extended", "java_build_command": "./gradlew --no-daemon assembleDebug", "excludes": []}
        self.addCleanup(shutil.rmtree, server.SCANS_DIR / "pipe0001", True)
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def scan(self, langs):
        job = server.start_job("scan", "t", lambda j: server.run_scan(j, self.repo, langs))
        return wait(job)

    def calls(self):
        return [json.loads(l) for l in self.log.read_text(encoding="utf-8").splitlines()] if self.log.exists() else []

    def meta(self, job):
        return json.loads((server.scan_dir(self.repo["id"], job.scan_id) / "meta.json").read_text(encoding="utf-8"))

    def test_success_uses_the_right_command_lines_and_cleans_up(self):
        head = git(self.root, "rev-parse", "HEAD")
        job = self.scan(["java-kotlin", "javascript-typescript"])
        self.assertEqual(job.status, "succeeded", "\n".join(job.lines[-5:]))
        by_lang = {next(x.split("=")[1] for x in c if x.startswith("--language=")): c for c in self.calls() if c[:2] == ["database", "create"]}
        self.assertIn("--build-mode=manual", by_lang["java-kotlin"])                                  # java builds with the CI command
        self.assertIn("--command=./gradlew --no-daemon assembleDebug", by_lang["java-kotlin"])
        self.assertIn("--build-mode=none", by_lang["javascript-typescript"])                           # others need no build
        self.assertTrue(all(any(x.startswith("--common-caches=") for x in c) for c in by_lang.values()))
        analyze = [c for c in self.calls() if c[:2] == ["database", "analyze"]]
        self.assertTrue(all("--download" in c and "--format=sarif-latest" in c for c in analyze))
        self.assertTrue(any("codeql/java-queries:codeql-suites/java-security-extended.qls" in c for c in analyze))
        out = server.scan_dir(self.repo["id"], job.scan_id)
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["java-kotlin.sarif", "javascript-typescript.sarif", "meta.json"])   # no database left
        m = self.meta(job)
        self.assertEqual((m["status"], m["git"]["branch"], m["codeql_version"]), ("succeeded", "main", "9.9.9"))
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), head)                                   # the scanned repo's checkout never changes
        data = server.load_results(self.repo, job.scan_id)
        self.assertEqual({r["rule"] for r in data["results"]}, {"java/sensitive-log", "js/xss"})

    def test_build_only_language_is_skipped_not_failed(self):
        self.repo["languages"] = ["swift", "javascript-typescript"]
        job = self.scan(["swift", "javascript-typescript"])
        self.assertEqual(job.status, "succeeded")
        self.assertIn("swift", self.meta(job)["skipped"])
        self.assertFalse(any("--language=swift" in c for c in self.calls()))                           # never even tried

    def test_swift_and_csharp_scan_when_a_build_command_is_given(self):
        for lang, rule in (("swift", "swift/x"), ("csharp", "cs/x")):
            (self.sarif_dir / f"{lang}.sarif").write_text(json.dumps(sarif_with([(rule, "a.swift", 1, "s1")], rules=(rule,))), encoding="utf-8")
        self.repo["languages"] = ["swift", "csharp", "javascript-typescript"]
        self.repo["build_commands"] = {"swift": "xcodebuild -scheme App build"}                  # csharp has none
        job = self.scan(["swift", "csharp", "javascript-typescript"])
        self.assertEqual(job.status, "succeeded", "\n".join(job.lines[-5:]))
        creates = {next(x.split("=")[1] for x in c if x.startswith("--language=")): c for c in self.calls() if c[:2] == ["database", "create"]}
        self.assertIn("--build-mode=manual", creates["swift"])
        self.assertIn("--command=xcodebuild -scheme App build", creates["swift"])
        self.assertNotIn("csharp", creates)                                                       # still skipped: no build command
        self.assertIn("csharp", self.meta(job)["skipped"])
        self.assertIn("build command", self.meta(job)["skipped"]["csharp"])

    def test_gradlew_command_is_adapted_on_windows(self):
        self.repo["languages"] = ["java-kotlin"]
        with mock.patch.object(server, "IS_WIN", True):
            job = self.scan(["java-kotlin"])
        create = next(c for c in self.calls() if c[:2] == ["database", "create"])
        self.assertIn("--command=gradlew.bat --no-daemon assembleDebug", create)

    def test_only_skipped_languages_fail_with_a_clear_message(self):
        self.repo["languages"] = ["swift"]
        job = self.scan(["swift"])
        self.assertEqual(job.status, "failed")
        self.assertIn("every selected language was skipped", "\n".join(job.lines))

    def test_one_failing_language_does_not_lose_the_other(self):
        with mock.patch.dict(os.environ, {"FAKE_FAIL": "javascript-typescript"}):
            job = self.scan(["java-kotlin", "javascript-typescript"])
        self.assertEqual(job.status, "failed")
        m = self.meta(job)
        self.assertIn("javascript-typescript", m["errors"])
        self.assertTrue((server.scan_dir(self.repo["id"], job.scan_id) / "java-kotlin.sarif").exists())      # partial result is kept

    def test_branch_switched_during_the_scan_is_reported(self):
        with mock.patch.dict(os.environ, {"FAKE_SWITCH": "other"}):
            job = self.scan(["javascript-typescript"])
        m = self.meta(job)
        self.assertEqual(m["git_changed_during_scan"]["branch"], "other")
        self.assertIn("WARNING: the checked-out branch/commit changed during the scan", "\n".join(job.lines))

    def test_detached_head_is_recorded(self):
        git(self.root, "checkout", "-q", "--detach")
        job = self.scan(["javascript-typescript"])
        g = self.meta(job)["git"]
        self.assertTrue(g["detached"])
        self.assertIsNone(g["branch"])
        self.assertIn("detached HEAD", "\n".join(job.lines))

    def test_not_a_git_repository(self):
        shutil.rmtree(self.root / ".git")
        job = self.scan(["javascript-typescript"])
        self.assertEqual(job.status, "succeeded")
        self.assertFalse(self.meta(job)["git"]["is_git"])
        self.assertIn("Not a git repository", "\n".join(job.lines))

    def test_cancel_kills_the_cli_and_marks_the_scan_cancelled(self):
        with mock.patch.dict(os.environ, {"FAKE_SLEEP_CREATE": "30"}):
            job = server.start_job("scan", "t", lambda j: server.run_scan(j, self.repo, ["javascript-typescript"]))
            end = time.time() + 20
            while not job.proc and time.time() < end:
                time.sleep(0.05)
            self.assertIsNotNone(job.proc, "scan never started the CLI")
            pid = job.proc.pid
            t0 = time.time()
            self.assertTrue(server.cancel_job())
            wait(job, 20)
        self.assertEqual(job.status, "cancelled")
        self.assertLess(time.time() - t0, 15)                                                          # did not wait for the 30 s sleep
        self.assertEqual(self.meta(job)["status"], "cancelled")
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def test_two_scans_in_the_same_second_get_different_ids(self):
        with mock.patch.object(server.time, "strftime", return_value="20260101-000000"):
            a = self.scan(["javascript-typescript"])
            b = self.scan(["javascript-typescript"])
        self.assertEqual((a.status, b.status), ("succeeded", "succeeded"), "\n".join(b.lines[-3:]))
        self.assertNotEqual(a.scan_id, b.scan_id)

    def test_missing_cli_is_a_clear_error(self):
        with mock.patch.object(server, "codeql_bin", lambda: None):
            job = self.scan(["javascript-typescript"])
        self.assertEqual(job.status, "failed")
        self.assertIn("CodeQL CLI not found", "\n".join(job.lines))


if __name__ == "__main__":
    unittest.main()
