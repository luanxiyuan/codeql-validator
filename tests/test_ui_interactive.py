"""Interactive UI tests: a real (headless) Chrome/Edge is driven like a user — type a rule, pick it with the keyboard, read the verdict.

POSIX + Chrome/Chromium/Edge only (uses tests/cdp.py, a CDP-over-pipe client); skipped elsewhere. Data is seeded in the temp data dir.
Visual quality is still a human/screenshot job: `Page.screenshot()` in tests/cdp.py makes that easy.
"""
import json
import threading
import unittest
from pathlib import Path
from unittest import mock

from tests.cdp import SUPPORTED, Browser
from tests.test_server import TMP, add_scan, make_repo, sarif_with, server
from tests.test_ui_smoke import BROWSER

RULES = ("java/sensitive-log", "java/unused", "java/clean")
FIX = lambda *a: sarif_with(list(a), rules=RULES)   # noqa: E731 - brief fixture helper


@unittest.skipUnless(BROWSER and SUPPORTED, "needs Chrome/Chromium/Edge on macOS or Linux")
class Interactive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with mock.patch.object(server, "auto_check_loop", lambda: None):
            cls.httpd = server.make_server(0)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.httpd.server_address[1]}/"
        cls.browser = Browser(BROWSER)
        cls.n = 0

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.httpd.shutdown()

    def setUp(self):
        self.saved = server.load_config()

    def tearDown(self):
        if getattr(self, "page", None):
            self.page.close()
            self.page = None
        server.save_config(self.saved)

    def open_repo(self, *scans, name="ui-repo"):
        """Register a repository with the given scans [(scan_id, sarif)] and open the page on it."""
        type(self).n += 1
        root = make_repo(Path(TMP) / f"ui{self.n}")
        repo = server.sanitize_repo({"path": str(root), "languages": ["java-kotlin"], "name": f"{name}-{self.n}"})
        repo["id"] = f"ui{self.n:04d}"
        cfg = server.load_config()
        cfg["repos"] = [repo]
        server.save_config(cfg)
        for scan_id, sarif in scans:
            add_scan(repo, scan_id, sarif=sarif)
        page = self.browser.open(self.url)
        page.eval("localStorage.clear()")
        page.reload()
        page.wait_for(f"document.querySelector('#repoName') && document.querySelector('#repoName').textContent === {json.dumps(repo['name'])}")
        page.wait_for("document.querySelector('#resSummary').textContent !== ''")      # set by render(): results are loaded and shown
        self.browser.events.clear()
        self.page = page
        return page

    def pick_rule(self, page, typed, expect_in_list=True):
        page.type_into("#ruleInput", typed)
        if expect_in_list:
            page.wait_for("document.querySelectorAll('#ruleList li[data-i]').length > 0")
            page.press("ArrowDown")
        page.press("Enter")
        page.wait_for("!document.querySelector('#verdict').hidden")

    def test_rule_with_remaining_alerts_shows_red_verdict_and_previous_count(self):
        page = self.open_repo(("20260101-000000", FIX(("java/sensitive-log", "src/A.java", 3, "h1"), ("java/sensitive-log", "src/B.java", 9, "h2"))),
                              ("20260102-000000", FIX(("java/sensitive-log", "src/A.java", 3, "h1"))))
        self.pick_rule(page, "sensitive")
        self.assertIn("verdict bad", page.eval("document.querySelector('#verdict').className"))
        verdict = page.text("#verdict")
        self.assertIn("1 alert still reported for java/sensitive-log", verdict)
        self.assertIn("2 alerts", verdict)                                    # "Previous scan (…): 2 alerts."
        self.assertEqual(page.js_errors(), [])

    def test_fixed_rule_shows_green_verdict(self):
        page = self.open_repo(("20260101-000000", FIX(("java/sensitive-log", "src/A.java", 3, "h1"), ("java/sensitive-log", "src/B.java", 9, "h2"))),
                              ("20260102-000000", FIX()))
        self.pick_rule(page, "java/sensitive-log")
        self.assertIn("verdict ok", page.eval("document.querySelector('#verdict').className"))
        self.assertIn("No alerts for java/sensitive-log", page.text("#verdict"))
        self.assertIn("Previous scan", page.text("#verdict"))
        self.assertIn("2 fixed", page.text("#resCompare"))
        self.assertEqual(page.eval("document.querySelectorAll('.alert').length"), 0)
        self.assertEqual(page.js_errors(), [])

    def test_rule_that_did_not_run_is_yellow_not_green(self):
        page = self.open_repo(("20260101-000000", FIX(("java/sensitive-log", "src/A.java", 3, "h1"))))
        self.pick_rule(page, "js/xss", expect_in_list=False)               # not in the list: Enter keeps what was typed
        self.assertIn("verdict warn", page.eval("document.querySelector('#verdict').className"))
        self.assertIn("Rule not evaluated", page.text("#verdict"))
        self.assertNotIn("verdict ok", page.eval("document.querySelector('#verdict').className"))

    def test_clean_rule_that_ran_is_green(self):
        page = self.open_repo(("20260101-000000", FIX(("java/sensitive-log", "src/A.java", 3, "h1"))))
        self.pick_rule(page, "java/clean")
        self.assertIn("verdict ok", page.eval("document.querySelector('#verdict').className"))

    def test_new_alerts_are_badged_and_compare_summary_is_shown(self):
        page = self.open_repo(("20260101-000000", FIX(("java/sensitive-log", "src/A.java", 3, "h1"), ("java/sensitive-log", "src/B.java", 9, "h2"))),
                              ("20260102-000000", FIX(("java/sensitive-log", "src/A.java", 3, "h1"), ("java/unused", "src/C.java", 1, "h3"))))
        self.assertEqual(page.eval("document.querySelectorAll('.alert').length"), 2)
        self.assertEqual(page.eval("document.querySelectorAll('.badge-new').length"), 1)
        self.assertIn("src/C.java", page.eval("document.querySelector('.badge-new').closest('.alert').innerText"))
        summary = page.text("#resCompare")
        for part in ("1 fixed", "1 new", "1 unchanged"):
            self.assertIn(part, summary)

    def test_first_scan_has_no_comparison_ui(self):
        page = self.open_repo(("20260101-000000", FIX(("java/sensitive-log", "src/A.java", 3, "h1"))))
        self.assertEqual(page.text("#resCompare").strip(), "")
        self.assertEqual(page.eval("document.querySelectorAll('.badge-new').length"), 0)

    def test_severity_pills_multi_select_and_reset(self):
        page = self.open_repo(("20260101-000000", FIX(("java/sensitive-log", "src/A.java", 3, "h1"))))
        page.click("[data-sev='high']")
        self.assertEqual(page.eval("document.querySelector('[data-sev=high]').getAttribute('aria-pressed')"), "true")
        page.click("[data-sev='medium']")
        self.assertEqual(page.eval("document.querySelectorAll('.sev-pill.on').length"), 2)       # several levels at once
        page.click("#clearFilters")
        self.assertEqual(page.eval("document.querySelectorAll('.sev-pill.on').length"), 0)

    def test_build_command_field_appears_for_swift_and_is_saved(self):
        page = self.open_repo(("20260101-000000", FIX(("java/sensitive-log", "src/A.java", 3, "h1"))))
        page.click("#repoEdit")
        page.wait_for("!document.querySelector('#repoModal').hidden")
        self.assertEqual(page.eval("document.querySelectorAll('#fOtherBuilds input').length"), 0)       # only java is selected: no extra field
        page.eval("(() => { const c = document.querySelector('#fLangs input[value=swift]'); c.checked = true; c.dispatchEvent(new Event('change', {bubbles: true})); })()")
        page.wait_for("document.querySelectorAll('#fOtherBuilds input[data-build=swift]').length === 1")
        page.type_into("#fOtherBuilds input[data-build=swift]", "xcodebuild -scheme App build")
        page.click("#fSave")
        page.wait_for("document.querySelector('#repoModal').hidden")
        saved = server.load_config()["repos"][0]
        self.assertEqual(saved["build_commands"], {"swift": "xcodebuild -scheme App build"})
        self.assertIn("swift", saved["languages"])
        page.click("#repoEdit")                                                                          # reopening shows the saved command
        page.wait_for("document.querySelector('#fOtherBuilds input[data-build=swift]') && document.querySelector('#fOtherBuilds input[data-build=swift]').value === 'xcodebuild -scheme App build'")
        self.assertEqual(page.js_errors(), [])

    # ── destructive buttons (window.confirm is stubbed: a native dialog would block the test driver) ──
    def test_delete_scan_button_removes_only_the_selected_scan(self):
        page = self.open_repo(("20260101-000000", FIX()), ("20260102-000000", FIX(("java/sensitive-log", "src/A.java", 3, "h1"))))
        rid = server.load_config()["repos"][0]["id"]
        page.eval("window.confirm = () => false")
        page.click("#scanDelete")                                                                       # declined: nothing happens
        self.assertEqual(page.eval("document.querySelectorAll('#scanSelect option').length"), 2)
        self.assertTrue(server.scan_dir(rid, "20260102-000000").exists())
        page.eval("window.confirm = () => true")
        page.click("#scanDelete")                                                                       # confirmed: the shown (newest) scan goes
        page.wait_for("document.querySelectorAll('#scanSelect option').length === 1")
        self.assertFalse(server.scan_dir(rid, "20260102-000000").exists())
        self.assertTrue(server.scan_dir(rid, "20260101-000000").exists())
        self.assertEqual(page.js_errors(), [])

    def test_remove_repository_button_keeps_the_folder_on_disk(self):
        page = self.open_repo(("20260101-000000", FIX()))
        repo = server.load_config()["repos"][0]
        page.eval("window.confirm = () => true")
        page.click("#repoDelete")
        page.wait_for("!document.querySelector('#emptyApp').hidden")                                    # back to the "add your first repository" state
        self.assertEqual(server.load_config()["repos"], [])
        self.assertFalse((server.SCANS_DIR / repo["id"]).exists())
        self.assertTrue(Path(repo["path"]).is_dir())                                                    # the user's repository is never touched
        self.assertEqual(page.js_errors(), [])

    # ── CodeQL update check feedback ──
    def check_updates(self, page, installed, release_json=None, offline=False):
        """Click “Check for updates” with GitHub mocked; return the toast text."""
        patches = [mock.patch.object(server, "managed_bin", lambda: "/fake/codeql"), mock.patch.object(server, "cli_version", lambda b: installed)]
        if offline:
            patches.append(mock.patch.object(server.urllib.request, "urlopen", side_effect=server.urllib.error.URLError("no network")))
        else:
            from tests.test_cli_management import Resp
            patches.append(mock.patch.object(server.urllib.request, "urlopen", side_effect=lambda *a, **k: Resp(release_json)))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        page.click("#cliCard")
        page.wait_for("!document.querySelector('#cliModal').hidden")
        page.eval("document.querySelector('#toast').textContent = ''")
        page.click("#cliCheck")
        page.wait_for("document.querySelector('#toast').textContent !== '' && !document.querySelector('#toast').hidden")
        return page.text("#toast")

    def test_update_check_says_what_it_found(self):
        from tests.test_cli_management import release
        page = self.open_repo(("20260101-000000", FIX()))
        self.assertEqual(self.check_updates(page, "2.0.0", release("v2.99.0")), "Update available: 2.0.0 → 2.99.0")

    def test_update_check_says_up_to_date(self):
        from tests.test_cli_management import release
        page = self.open_repo(("20260101-000000", FIX()))
        self.assertEqual(self.check_updates(page, "2.99.0", release("v2.99.0")), "You're up to date (CodeQL 2.99.0)")
        self.assertEqual(page.eval("document.querySelector('#cliCheck').disabled"), False)              # button usable again

    def test_update_check_reports_a_failed_check(self):
        page = self.open_repo(("20260101-000000", FIX()))
        self.assertIn("Could not check for updates", self.check_updates(page, "2.0.0", offline=True))

    # ── scan provenance bar ──
    def test_git_bar_flags_detached_head_and_a_branch_switch_during_the_scan(self):
        page = self.open_repo(("20260101-000000", FIX()))
        rid = server.load_config()["repos"][0]["id"]
        meta_file = server.scan_dir(rid, "20260101-000000") / "meta.json"
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        meta["git"].update(branch=None, detached=True)
        meta["git_changed_during_scan"] = {"branch": "other", "commit": "def5678"}
        meta_file.write_text(json.dumps(meta), encoding="utf-8")
        page.reload()
        page.wait_for("document.querySelector('#resSummary').textContent !== ''")
        bar = page.text("#gitBar")
        self.assertIn("detached HEAD", bar)
        self.assertIn("Branch changed during the scan (now other@def5678)", bar)
        self.assertIn("warn", page.eval("document.querySelector('#gitBar').className"))

    def test_in_app_folder_browser_navigates_and_chooses(self):
        page = self.open_repo(("20260101-000000", FIX()))
        repo = server.load_config()["repos"][0]
        page.click("#repoEdit")
        page.eval("document.querySelector('#fPath').value = " + json.dumps(repo["path"]))
        page.click("#fBrowse")                                                                          # no native picker in a plain browser → in-app browser
        page.wait_for("!document.querySelector('#browseModal').hidden && document.querySelector('#browseList [data-n=src]') !== null")
        self.assertIn(Path(repo["path"]).name, page.text("#browsePath"))
        page.click("#browseList [data-n=src]")
        page.wait_for("document.querySelector('#browsePath').textContent.replace(/\\\\/g, '/').includes('/src')")
        page.click("#browseUp")
        page.wait_for("!document.querySelector('#browsePath').textContent.replace(/\\\\/g, '/').endsWith('/src')")
        page.click("#browseChoose")
        page.wait_for("document.querySelector('#browseModal').hidden")
        self.assertEqual(Path(page.eval("document.querySelector('#fPath').value")).resolve(), Path(repo["path"]).resolve())
        self.assertEqual(page.js_errors(), [])

    def test_expanding_an_alert_loads_the_code_snippet(self):
        page = self.open_repo(("20260101-000000", FIX(("java/sensitive-log", "src/A.java", 3, "h1"))))
        page.click(".alert-head")
        page.wait_for("document.querySelector('[data-snip]') && document.querySelector('[data-snip]').innerText.includes('log(token)')")
        self.assertEqual(page.js_errors(), [])


if __name__ == "__main__":
    unittest.main()
