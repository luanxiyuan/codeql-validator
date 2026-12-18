"""Unit + API tests for server.py (standard library only):  python3 -m unittest discover -s tests -v

SAFETY: the data folders are redirected to a throw-away directory BEFORE server is imported, so a test can
never read, overwrite or delete the real data/ (an earlier test run once wiped the user's repositories).
No test touches the network or runs a real CodeQL.
"""
import http.client
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

TMP = tempfile.mkdtemp(prefix="codeql-validator-test-")
os.environ["CODEQL_VALIDATOR_HOME"] = TMP
os.environ["CODEQL_VALIDATOR_DATA"] = TMP
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server  # noqa: E402

assert Path(server.DATA).resolve() == Path(TMP).resolve() and Path(server.USER_DATA).resolve() == Path(TMP).resolve(), "tests must use a temp data dir"


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


def make_repo(root, with_workflow=True):
    root = Path(root)
    (root / "src").mkdir(parents=True)
    (root / "src" / "A.java").write_text("class A {\n  void f() {\n    log(token);\n  }\n}\n", encoding="utf-8")
    (root / "app.js").write_text("x\n", encoding="utf-8")
    if with_workflow:
        wf = root / ".github" / "workflows"
        wf.mkdir(parents=True)
        (wf / "codeql.yml").write_text(
            "name: CodeQL\njobs:\n  analyze:\n    strategy:\n      matrix:\n        include:\n"
            "          - language: java-kotlin\n          - language: actions\n"
            "    steps:\n      - uses: github/codeql-action/init@v3\n        with:\n          queries: security-and-quality\n"
            "      - run: |\n          ./gradlew --no-daemon assembleDebug\n", encoding="utf-8")
    return root


SARIF = {"runs": [{"tool": {"driver": {"rules": [
    {"id": "java/sensitive-log", "shortDescription": {"text": "Sensitive log"}, "fullDescription": {"text": "why"},
     "properties": {"security-severity": "7.5", "tags": ["security", "external/cwe/cwe-532"]}},
    {"id": "java/unused", "properties": {"problem.severity": "warning"}}]}},
    "results": [
        {"ruleId": "java/sensitive-log", "message": {"text": "see [this](1) value"},
         "locations": [{"physicalLocation": {"artifactLocation": {"uri": "src/A.java"}, "region": {"startLine": 3}}}],
         "codeFlows": [{"threadFlows": [{"locations": [
             {"location": {"physicalLocation": {"artifactLocation": {"uri": "src/A.java"}, "region": {"startLine": 1}}, "message": {"text": "src"}}},
             {"location": {"physicalLocation": {"artifactLocation": {"uri": "src/A.java"}, "region": {"startLine": 3}}, "message": {"text": "sink"}}}]}]}]},
        {"ruleId": "java/sensitive-log", "message": {"text": "in build output"},
         "locations": [{"physicalLocation": {"artifactLocation": {"uri": "app/build/gen/B.java"}, "region": {"startLine": 1}}}]}]}]}


def sarif_with(alerts, rules=("java/sensitive-log", "java/unused")):
    """SARIF with the given alerts [(rule, path, line, fingerprint)] and every rule in `rules` evaluated."""
    return {"runs": [{"tool": {"driver": {"rules": [{"id": r, "properties": {"security-severity": "7.5"}} for r in rules]}},
                      "results": [{"ruleId": rule, "message": {"text": f"{rule} at {path}:{line}"}, "partialFingerprints": {"primaryLocationLineHash": fp},
                                   "locations": [{"physicalLocation": {"artifactLocation": {"uri": path}, "region": {"startLine": line}}}]}
                                  for rule, path, line, fp in alerts]}]}


def add_scan(repo, scan_id="20260101-000000", status="succeeded", sarif=None, lang="java-kotlin"):
    d = server.scan_dir(repo["id"], scan_id)
    d.mkdir(parents=True)
    (d / f"{lang}.sarif").write_text(json.dumps(sarif or SARIF), encoding="utf-8")
    meta = {"id": scan_id, "repo_id": repo["id"], "repo_name": repo["name"], "languages": [lang], "suite": "security-extended",
            "codeql_version": "2.27.6", "started": 1767225600.0, "finished": 1767225700.0, "status": status, "errors": {}, "skipped": {},
            "git": {"is_git": True, "branch": "main", "detached": False, "commit": "abc1234", "subject": "init", "dirty_files": 2, "dirty_sample": ["a", "b"]}}
    server.write_meta(d, meta)
    return d


class PureFunctions(unittest.TestCase):
    def test_vtuple(self):
        self.assertEqual(server.vtuple("2.27.6"), (2, 27, 6))
        self.assertGreater(server.vtuple("2.27.10"), server.vtuple("2.27.6"))   # numeric, not lexical
        self.assertEqual(server.vtuple(None), ())

    def test_glob_regex(self):
        rx = server.glob_regex("**/build/**")
        self.assertTrue(rx.match("app/build/gen/B.java"))
        self.assertTrue(rx.match("build/x"))
        self.assertFalse(rx.match("src/builder/x.java"))
        self.assertTrue(server.glob_regex("*.min.js").match("a.min.js"))
        self.assertFalse(server.glob_regex("*.min.js").match("dir/a.min.js"))   # single * never crosses a slash

    def test_severity_of(self):
        s = server.severity_of
        self.assertEqual(s({"security-severity": "9.8"}, None), ("critical", 9.8))
        self.assertEqual(s({"security-severity": "7.5"}, None)[0], "high")
        self.assertEqual(s({"security-severity": "5.0"}, None)[0], "medium")
        self.assertEqual(s({"security-severity": "2.0"}, None)[0], "low")
        self.assertEqual(s({"problem.severity": "error"}, None), ("error", None))
        self.assertEqual(s({"problem.severity": "recommendation"}, None)[0], "note")
        self.assertEqual(s({}, "note")[0], "note")

    def test_bundle_asset_name_per_platform(self):
        cases = [(("Darwin", "arm64"), "codeql-bundle-osx64.tar.gz"), (("Linux", "x86_64"), "codeql-bundle-linux64.tar.gz"),
                 (("Linux", "aarch64"), "codeql-bundle-linux-arm64.tar.gz"), (("Windows", "AMD64"), "codeql-bundle-win64.tar.gz")]
        for (system, machine), want in cases:
            with mock.patch.object(server.platform, "system", return_value=system), mock.patch.object(server.platform, "machine", return_value=machine):
                self.assertEqual(server.bundle_asset_name(), want)

    def test_app_data_dir_per_platform(self):
        with mock.patch.object(server, "IS_WIN", True), mock.patch.dict(os.environ, {"LOCALAPPDATA": r"C:\Users\you\AppData\Local"}):
            self.assertEqual(server.app_data_dir().name, "CodeQL Validator")
            self.assertIn("AppData", str(server.app_data_dir()))
        with mock.patch.object(server, "IS_WIN", False), mock.patch.object(server, "IS_MAC", True):
            self.assertEqual(server.app_data_dir().parts[-3:], ("Library", "Application Support", "CodeQL Validator"))

    @unittest.skipIf(sys.platform == "win32", "symlinks need a privilege on Windows; set_current uses a junction there")
    def test_set_current_symlink(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(server, "CLI_DIR", Path(t)), mock.patch.object(server, "IS_WIN", False):
            (Path(t) / "1.0.0").mkdir()
            (Path(t) / "2.0.0").mkdir()
            server.set_current("1.0.0")
            self.assertEqual(os.readlink(Path(t) / "current"), "1.0.0")
            server.set_current("2.0.0")          # replaces an existing link
            self.assertEqual(os.readlink(Path(t) / "current"), "2.0.0")
            self.assertEqual([p.name for p in server.real_version_dirs()].sort(), ["1.0.0", "2.0.0"].sort())


class Repositories(unittest.TestCase):
    def setUp(self):                                    # expectations below are the POSIX ones; the Windows test patches IS_WIN itself
        p = mock.patch.object(server, "IS_WIN", False)
        p.start()
        self.addCleanup(p.stop)

    def test_detect_prefers_ci_languages_and_reads_build_command(self):
        with tempfile.TemporaryDirectory() as t:
            d = server.detect_repo(make_repo(Path(t) / "r"))
        self.assertEqual(d["languages"], ["actions", "java-kotlin"])            # what CI scans
        self.assertIn("javascript-typescript", d["also_detected"])              # found in the tree but offered only
        self.assertEqual(d["suite"], "security-and-quality")
        self.assertTrue(d["java_build_command"].endswith("--no-daemon assembleDebug"))

    def test_detect_gradlew_becomes_bat_on_windows(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(server, "IS_WIN", True):
            d = server.detect_repo(make_repo(Path(t) / "r"))
        self.assertTrue(d["java_build_command"].startswith("gradlew.bat "))

    def test_detect_single_line_run_gradlew(self):
        """backlog B3: `run: ./gradlew …` on one line (not only inside a `run: |` block)."""
        with tempfile.TemporaryDirectory() as t:
            root = make_repo(Path(t) / "r")
            wf = root / ".github" / "workflows" / "codeql.yml"
            wf.write_text(wf.read_text(encoding="utf-8").replace("run: |\n          ./gradlew", "run: ./gradlew"), encoding="utf-8")
            self.assertIn("run: ./gradlew", wf.read_text(encoding="utf-8"))
            d = server.detect_repo(root)
        self.assertEqual(d["java_build_command"], "./gradlew --no-daemon assembleDebug")

    def test_detect_gradlew_with_trailing_comment_and_env(self):
        with tempfile.TemporaryDirectory() as t:
            root = make_repo(Path(t) / "r")
            wf = root / ".github" / "workflows" / "codeql.yml"
            wf.write_text(wf.read_text(encoding="utf-8").replace("run: |\n          ./gradlew --no-daemon assembleDebug",
                                                                    "run: |\n          chmod +x gradlew\n          ./gradlew --no-daemon assembleDebug\n"), encoding="utf-8")
            d = server.detect_repo(root)
        self.assertEqual(d["java_build_command"], "./gradlew --no-daemon assembleDebug")

    def test_build_commands_for_build_only_languages(self):
        with tempfile.TemporaryDirectory() as t:
            r = server.sanitize_repo({"path": t, "languages": ["swift", "go"], "build_commands": {
                "swift": "  xcodebuild -scheme App build ", "csharp": "", "go": "go build ./...", "java-kotlin": "ignored here", "bogus": "x"}})
        self.assertEqual(r["build_commands"], {"swift": "xcodebuild -scheme App build"})     # trimmed; empty, non-build and unknown languages dropped
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(server.sanitize_repo({"path": t, "languages": ["go"]})["build_commands"], {})

    def test_windows_build_command_normalisation(self):
        n = server.normalize_build_command
        with mock.patch.object(server, "IS_WIN", True):
            self.assertEqual(n("./gradlew --no-daemon assembleDebug"), "gradlew.bat --no-daemon assembleDebug")
            self.assertEqual(n(".\\gradlew assembleDebug"), "gradlew.bat assembleDebug")
            self.assertEqual(n("gradlew.bat build"), "gradlew.bat build")
            self.assertEqual(n("./gradlewX x"), "./gradlewX x")                                  # only the wrapper itself
            self.assertEqual(n("  dotnet build "), "dotnet build")
        with mock.patch.object(server, "IS_WIN", False):
            self.assertEqual(n("./gradlew assembleDebug"), "./gradlew assembleDebug")

    def test_detect_without_workflow_uses_tree_languages(self):
        with tempfile.TemporaryDirectory() as t:
            d = server.detect_repo(make_repo(Path(t) / "r", with_workflow=False))
        self.assertEqual(d["languages"], ["java-kotlin", "javascript-typescript"])
        self.assertEqual(d["suite"], "security-extended")

    def test_sanitize_repo_validation(self):
        with tempfile.TemporaryDirectory() as t:
            ok = server.sanitize_repo({"path": t, "languages": ["java-kotlin", "bogus"]})
            self.assertEqual(ok["languages"], ["java-kotlin"])
            self.assertEqual(ok["excludes"], server.DEFAULT_EXCLUDES)
            with self.assertRaises(ValueError):
                server.sanitize_repo({"path": t, "languages": []})
            with self.assertRaises(ValueError):
                server.sanitize_repo({"path": t, "languages": ["go"], "suite": "nope"})
            with self.assertRaises(ValueError):
                server.sanitize_repo({"path": t + "/missing", "languages": ["go"]})


class RemoveTree(unittest.TestCase):
    def test_removes_read_only_files_and_dirs(self):
        """Windows keeps read-only attributes on build output; a plain rmtree(ignore_errors) silently leaves it behind."""
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / "x"
            (d / "sub").mkdir(parents=True)
            f = d / "sub" / "ro.txt"
            f.write_text("x", encoding="utf-8")
            os.chmod(f, 0o444)
            os.chmod(d / "sub", 0o555)             # POSIX: a read-only directory blocks deleting its entries
            server.rmtree(d)
            self.assertFalse(d.exists())

    def test_missing_path_is_fine(self):
        server.rmtree(Path(TMP) / "does-not-exist")

    def test_strict_raises_when_something_stays(self):
        with tempfile.TemporaryDirectory() as t, mock.patch.object(server.shutil, "rmtree", side_effect=PermissionError("locked")):
            d = Path(t) / "y"
            d.mkdir()
            with self.assertRaises(OSError):
                server.rmtree(d, strict=True)
            server.rmtree(d)                        # non-strict (temp DB cleanup) never raises

    def test_windows_extended_prefix(self):
        with mock.patch.object(server, "IS_WIN", True):
            self.assertEqual(server.long_path(r"C:\a\b"), "\\\\?\\C:\\a\\b")
            self.assertEqual(server.long_path("\\\\?\\C:\\a"), "\\\\?\\C:\\a")           # idempotent
        with mock.patch.object(server, "IS_WIN", False):
            self.assertEqual(server.long_path("/tmp/a"), "/tmp/a")                       # unchanged off Windows
        with mock.patch.object(server, "IS_WIN", True):
            self.assertEqual(server.long_path("\\\\srv\\share\\x"), "\\\\?\\UNC\\srv\\share\\x")


class Results(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = make_repo(Path(self.tmp) / "r")
        self.repo = {"id": "rid1", "name": "r", "path": str(self.root), "languages": ["java-kotlin"], "suite": "security-extended",
                     "java_build_command": "", "excludes": server.DEFAULT_EXCLUDES}
        add_scan(self.repo)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        shutil.rmtree(server.SCANS_DIR / "rid1", ignore_errors=True)

    def test_load_results_applies_excludes_and_counts(self):
        data = server.load_results(self.repo, "20260101-000000")
        self.assertEqual(data["excluded"], 1)                                  # app/build/** is hidden
        self.assertEqual(len(data["results"]), 1)
        rules = {r["id"]: r for r in data["rules"]}
        self.assertEqual(rules["java/sensitive-log"]["count"], 1)
        self.assertEqual(rules["java/sensitive-log"]["severity"], "high")
        self.assertEqual(rules["java/unused"]["count"], 0)                     # evaluated, no alert => "fixed" verdict in the UI
        res = data["results"][0]
        self.assertEqual(res["message"], "see this value")                      # [text](n) links are flattened
        self.assertEqual([s["line"] for s in res["flow"]], [1, 3])

    def test_read_snippet_blocks_path_traversal(self):
        with self.assertRaises(ValueError):
            server.read_snippet(self.repo, "../../etc/passwd", 1, 1)
        self.assertTrue(server.read_snippet(self.repo, "src/A.java", 3, 3)["lines"][2]["hit"] in (True, False))
        self.assertTrue(server.read_snippet(self.repo, "nope.java", 1, 1)["missing"])

    def test_ai_text_has_required_sections(self):
        data = server.load_results(self.repo, "20260101-000000")
        text = server.build_ai_text(self.repo, data, data["results"])
        for needle in ("# CodeQL alert to fix", "branch `main` at commit `abc1234`", "2 uncommitted files", "java/sensitive-log",
                       "### Data flow (source to sink)", "src/A.java:3", ">3 |"):
            self.assertIn(needle, text)


class CompareScans(unittest.TestCase):
    """Before/after view: what a fix changed relative to the previous successful scan of the same repository."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = {"id": "cmp1", "name": "r", "path": str(make_repo(Path(self.tmp) / "r")), "languages": ["java-kotlin"], "suite": "security-extended",
                     "java_build_command": "", "excludes": server.DEFAULT_EXCLUDES}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)
        shutil.rmtree(server.SCANS_DIR / "cmp1", ignore_errors=True)

    def test_first_scan_has_nothing_to_compare(self):
        add_scan(self.repo, "20260101-000000", sarif=sarif_with([("java/sensitive-log", "src/A.java", 3, "h1")]))
        data = server.load_results(self.repo, "20260101-000000", compare=True)
        self.assertIsNone(data["compare"])
        self.assertNotIn("new", data["results"][0])

    def test_fixed_new_and_unchanged(self):
        add_scan(self.repo, "20260101-000000", sarif=sarif_with(
            [("java/sensitive-log", "src/A.java", 3, "h1"), ("java/sensitive-log", "src/B.java", 9, "h2")]))
        add_scan(self.repo, "20260102-000000", sarif=sarif_with(
            [("java/sensitive-log", "src/A.java", 5, "h1"),            # same alert, the code above it moved (line changed, fingerprint did not)
             ("java/unused", "src/C.java", 1, "h3")]))                 # a new alert
        data = server.load_results(self.repo, "20260102-000000", compare=True)
        c = data["compare"]
        self.assertEqual(c["scan_id"], "20260101-000000")
        self.assertEqual((c["fixed"], c["new"], c["unchanged"]), (1, 1, 1))
        self.assertEqual(c["rule_counts"], {"java/sensitive-log": 2, "java/unused": 0})   # counts in the PREVIOUS scan
        self.assertEqual(c["fixed_by_rule"], {"java/sensitive-log": 1})
        flags = {r["path"]: r["new"] for r in data["results"]}
        self.assertEqual(flags, {"src/A.java": False, "src/C.java": True})
        self.assertEqual(c["git"]["branch"], "main")

    def test_failed_and_newer_scans_are_not_the_baseline(self):
        add_scan(self.repo, "20260101-000000", sarif=sarif_with([("java/sensitive-log", "src/A.java", 3, "h1")]))
        add_scan(self.repo, "20260102-000000", status="failed", sarif=sarif_with([]))
        add_scan(self.repo, "20260103-000000", sarif=sarif_with([]))
        add_scan(self.repo, "20260104-000000", sarif=sarif_with([("java/sensitive-log", "src/A.java", 3, "h1")]))
        self.assertEqual(server.load_results(self.repo, "20260103-000000", compare=True)["compare"]["scan_id"], "20260101-000000")   # skips the failed one
        self.assertEqual(server.load_results(self.repo, "20260103-000000", compare=True)["compare"]["fixed"], 1)
        self.assertEqual(server.load_results(self.repo, "20260104-000000", compare=True)["compare"]["scan_id"], "20260103-000000")  # never a newer scan
        self.assertEqual(server.load_results(self.repo, "20260104-000000", compare=True)["compare"]["new"], 1)

    def test_language_not_scanned_before_is_not_reported_as_new_or_fixed(self):
        add_scan(self.repo, "20260101-000000", lang="javascript-typescript", sarif=sarif_with([("js/xss", "a.js", 2, "x1")], rules=("js/xss",)))
        add_scan(self.repo, "20260102-000000", lang="java-kotlin", sarif=sarif_with([("java/sensitive-log", "src/A.java", 3, "h1")]))
        c = server.load_results(self.repo, "20260102-000000", compare=True)["compare"]
        self.assertEqual((c["fixed"], c["new"]), (0, 0))                       # the two scans share no language: nothing can be said
        self.assertEqual(c["rule_counts"], {})

    def test_language_that_failed_last_time_is_not_all_new(self):
        """The previous scan selected two languages but one failed (no SARIF). Its alerts must not all be reported as new."""
        prev = add_scan(self.repo, "20260101-000000", sarif=sarif_with([("java/sensitive-log", "src/A.java", 3, "h1")]))
        meta = json.loads((prev / "meta.json").read_text(encoding="utf-8"))
        meta["languages"] = ["java-kotlin", "javascript-typescript"]
        meta["errors"] = {"javascript-typescript": "database create failed"}
        server.write_meta(prev, meta)
        cur = add_scan(self.repo, "20260102-000000", sarif=sarif_with([("java/sensitive-log", "src/A.java", 3, "h1")]))
        (cur / "javascript-typescript.sarif").write_text(json.dumps(sarif_with([("js/xss", "a.js", 2, "x1")], rules=("js/xss",))), encoding="utf-8")
        meta = json.loads((cur / "meta.json").read_text(encoding="utf-8"))
        meta["languages"] = ["java-kotlin", "javascript-typescript"]
        server.write_meta(cur, meta)
        data = server.load_results(self.repo, "20260102-000000", compare=True)
        self.assertEqual(data["compare"]["new"], 0)
        self.assertFalse(any(r["new"] for r in data["results"]))

    def test_falls_back_to_rule_path_line_without_fingerprints(self):
        plain = lambda line: {"runs": [{"tool": {"driver": {"rules": [{"id": "r/x"}]}}, "results": [
            {"ruleId": "r/x", "message": {"text": "m"}, "locations": [{"physicalLocation": {"artifactLocation": {"uri": "a.java"}, "region": {"startLine": line}}}]}]}]}
        add_scan(self.repo, "20260101-000000", sarif=plain(4))
        add_scan(self.repo, "20260102-000000", sarif=plain(4))
        c = server.load_results(self.repo, "20260102-000000", compare=True)["compare"]
        self.assertEqual((c["fixed"], c["new"], c["unchanged"]), (0, 0, 1))

    def test_comparison_is_opt_in(self):
        add_scan(self.repo, "20260101-000000", sarif=sarif_with([("java/sensitive-log", "src/A.java", 3, "h1")]))
        self.assertIsNone(server.load_results(self.repo, "20260101-000000").get("compare"))     # default: no comparison (copy-for-AI path)


class HttpApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with mock.patch.object(server, "auto_check_loop", lambda: None):       # no GitHub calls from tests
            cls.httpd = server.make_server(0)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.tmp = tempfile.mkdtemp()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def call(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body)
            h["Content-Type"] = "application/json"
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        raw = r.read()
        c.close()
        return r.status, raw

    def token(self):
        status, raw = self.call("GET", "/")
        self.assertEqual(status, 200)
        return re.search(rb"[\w\-]{20,}", raw[raw.find(b"TOKEN") if b"TOKEN" in raw else 0:]) and server.TOKEN

    def api(self, method, path, body=None):
        status, raw = self.call(method, path, body, {"X-Token": server.TOKEN})
        return status, json.loads(raw)

    def test_security_gates(self):
        self.assertEqual(self.call("GET", "/api/state")[0], 403)                                   # no token
        self.assertEqual(self.call("GET", "/api/state", headers={"X-Token": "wrong"})[0], 403)
        self.assertEqual(self.call("GET", "/api/state", headers={"X-Token": server.TOKEN, "Host": "evil.example"})[0], 403)
        self.assertEqual(self.call("GET", "/api/state", headers={"X-Token": server.TOKEN, "Origin": "http://evil.example"})[0], 403)
        self.assertEqual(self.call("GET", "/../server.py")[0], 404)                                 # static path traversal
        self.assertEqual(self.call("GET", "/%2e%2e/server.py")[0], 404)

    def test_bad_content_length_and_oversized_body(self):
        h = {"X-Token": server.TOKEN, "Content-Type": "application/json"}
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.putrequest("POST", "/api/settings")
        c.putheader("X-Token", server.TOKEN)
        c.putheader("Content-Length", "abc")
        c.endheaders()
        self.assertEqual(c.getresponse().status, 400)
        c.close()
        status, _ = self.call("POST", "/api/settings", None, {**h, "Content-Length": str(server.MAX_BODY + 1)})
        self.assertEqual(status, 413)

    def test_unexpected_error_is_a_json_500_not_a_dropped_connection(self):
        with mock.patch.object(server, "route", side_effect=TypeError("boom")):
            status, body = self.api("GET", "/api/state")
        self.assertEqual(status, 500)
        self.assertEqual(body, {"error": "internal error"})          # no internals leaked to the page

    def test_delete_scan_reports_failure_instead_of_ok(self):
        root = make_repo(Path(self.tmp) / "stuck")
        st, repo = self.api("POST", "/api/repos", {"path": str(root), "languages": ["java-kotlin"]})
        add_scan(repo, "20260105-000000")
        with mock.patch.object(server.shutil, "rmtree", side_effect=PermissionError("locked")):
            status, body = self.api("DELETE", f"/api/scans?repo={repo['id']}&scan=20260105-000000")
        self.assertEqual(status, 400)
        self.assertIn("locked", body["error"])

    def test_folder_browser_lists_drives_on_windows(self):
        """The in-app folder browser (fallback when the native picker is unavailable) must be able to leave a drive root on Windows."""
        with mock.patch.object(server, "IS_WIN", True), mock.patch.object(server, "list_drives", lambda: ["C:\\", "D:\\"]):
            st, body = self.api("GET", "/api/fs?path=%40drives")
            self.assertEqual((st, body["dirs"], body["drives"], body["parent"]), (200, ["C:\\", "D:\\"], True, ""))
            st, body = self.api("GET", "/api/fs?path=" + os.path.abspath(os.sep))                      # a filesystem root: "up" leads to the drive list
            self.assertEqual(body["parent"], "@drives")
        st, body = self.api("GET", "/api/fs?path=" + self.tmp)                                          # elsewhere: unchanged behaviour
        self.assertEqual((body["parent"], body.get("drives", False)), (str(Path(self.tmp).resolve().parent), False))

    def test_state_lists_languages_that_take_a_build_command(self):
        st, body = self.api("GET", "/api/state")
        self.assertEqual(body["build_languages"], ["csharp", "swift"])

    def test_index_gets_token(self):
        status, raw = self.call("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(server.TOKEN.encode(), raw)
        self.assertNotIn(b"{{TOKEN}}", raw)

    def test_repo_and_scan_lifecycle(self):
        root = make_repo(Path(self.tmp) / "life")
        st, repo = self.api("POST", "/api/repos", {"path": str(root), "languages": ["java-kotlin"]})
        self.assertEqual(st, 200)
        add_scan(repo, "20260102-000000")
        st, body = self.api("GET", f"/api/scans?repo={repo['id']}")
        self.assertEqual([s["id"] for s in body["scans"]], ["20260102-000000"])
        st, body = self.api("GET", f"/api/results?repo={repo['id']}&scan=20260102-000000")
        self.assertEqual(len(body["results"]), 1)
        self.assertIn("compare", body)                                                              # the API always asks for the comparison
        self.assertEqual(self.api("GET", f"/api/results?repo={repo['id']}&scan=../x")[0], 400)     # scan id is validated
        st, body = self.api("POST", "/api/alert-text", {"repo_id": repo["id"], "scan_id": "20260102-000000", "ids": [body["results"][0]["id"]]})
        self.assertEqual(st, 200)
        self.assertIn("java/sensitive-log", body["text"])
        self.assertEqual(self.api("DELETE", f"/api/scans?repo={repo['id']}&scan=20260102-000000")[0], 200)   # delete a scan result
        self.assertFalse(server.scan_dir(repo["id"], "20260102-000000").exists())
        add_scan(repo, "20260103-000000")
        self.assertEqual(self.api("DELETE", f"/api/repos/{repo['id']}")[0], 200)                    # delete repo removes its scans
        self.assertFalse((server.SCANS_DIR / repo["id"]).exists())
        self.assertTrue(root.is_dir())                                                              # ...but never the user's folder

    def test_cannot_delete_running_scan_or_its_repo(self):
        root = make_repo(Path(self.tmp) / "busy")
        st, repo = self.api("POST", "/api/repos", {"path": str(root), "languages": ["java-kotlin"]})
        add_scan(repo, "20260104-000000")
        job = server.Job("scan", "x")
        job.repo_id, job.scan_id = repo["id"], "20260104-000000"
        with mock.patch.object(server, "current_job", job):
            self.assertEqual(self.api("DELETE", f"/api/scans?repo={repo['id']}&scan=20260104-000000")[0], 409)
            self.assertEqual(self.api("DELETE", f"/api/repos/{repo['id']}")[0], 409)
        self.assertEqual(self.api("DELETE", f"/api/repos/{repo['id']}")[0], 200)


if __name__ == "__main__":
    unittest.main()
