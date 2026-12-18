"""UI smoke test: loads the real page in headless Chrome/Edge against a seeded temp data dir and checks the rendered DOM and the console.

Skipped automatically when no Chrome/Chromium/Edge is found (set CHROME_BIN to point at one). It does NOT replace looking at a screenshot
or trying the real window (docs/engineering-method.md §B3); it catches "page does not render / JS throws" regressions.
"""
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from tests.test_server import TMP, add_scan, make_repo, server   # importing it redirects the data dirs to a temp folder first


def find_browser():
    cands = [os.environ.get("CHROME_BIN"),
             "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
             "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
             r"C:\Program Files\Google\Chrome\Application\chrome.exe", r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
             r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"]
    cands += [shutil.which(n) for n in ("google-chrome", "chromium", "chromium-browser", "chrome", "msedge")]
    return next((c for c in cands if c and os.path.exists(c)), None)


BROWSER = find_browser()


@unittest.skipUnless(BROWSER, "no Chrome/Chromium/Edge found (set CHROME_BIN)")
class PageSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with mock.patch.object(server, "auto_check_loop", lambda: None):
            cls.httpd = server.make_server(0)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.port = cls.httpd.server_address[1]
        cls.profile = tempfile.mkdtemp(prefix="cv-chrome-")

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        shutil.rmtree(cls.profile, ignore_errors=True)

    def setUp(self):
        self.saved = server.load_config()

    def tearDown(self):
        server.save_config(self.saved)

    def render(self, extra=()):
        r = subprocess.run([BROWSER, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check", f"--user-data-dir={self.profile}",
                            "--window-size=1320,880", "--virtual-time-budget=6000", "--enable-logging=stderr", "--v=0", *extra,
                            "--dump-dom", f"http://127.0.0.1:{self.port}/"], capture_output=True, text=True, timeout=90, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        errors = [l for l in r.stderr.splitlines() if "CONSOLE" in l and re.search(r'"(Uncaught|Failed to load|.*is not defined|.*is not a function)', l)]
        self.assertEqual(errors, [], "JavaScript errors in the page:\n" + "\n".join(errors))
        return r.stdout

    def test_populated_page_renders_scan_results(self):
        root = make_repo(Path(TMP) / "ui-demo")
        repo = server.sanitize_repo({"path": str(root), "languages": ["java-kotlin"], "name": "ui-demo-repo"})
        cfg = server.load_config()
        cfg["repos"] = [repo]
        server.save_config(cfg)
        add_scan(repo, "20260101-000000")
        dom = self.render()
        for needle in ("ui-demo-repo",                    # sidebar + header
                       "main@abc1234",                    # scan dropdown: branch@commit
                       "java/sensitive-log",              # rule offered in the rule list / chips
                       "Run scan", "Copy",                # main actions (Copy for AI)
                       "CodeQL"):                         # sidebar CodeQL status (version differs per machine)
            self.assertTrue(needle in dom, f"rendered page does not contain {needle!r} (page is {len(dom)} chars)")
        self.assertTrue(re.search(r'id="emptyApp"[^>]*hidden', dom), "empty state should be hidden when a repository exists")
        self.assertTrue("{{TOKEN}}" not in dom, "token placeholder was not substituted")

    def test_empty_state_without_repositories(self):
        cfg = server.load_config()
        cfg["repos"] = []
        server.save_config(cfg)
        dom = self.render()
        self.assertTrue("Add your first repository" in dom, "empty state text missing")
        self.assertFalse(re.search(r'id="emptyApp"[^>]*hidden', dom), "empty state should be visible without repositories")


if __name__ == "__main__":
    unittest.main()
