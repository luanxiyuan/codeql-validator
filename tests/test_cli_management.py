"""CodeQL CLI management without the network or a real CodeQL: release check, bundle download + SHA-256 + extraction, version pruning,
brew update, bootstrap from an installed CLI. (The real bundle is ~1.2 GB; a tiny tar.gz with a script named `codeql` stands in for it.)"""
import hashlib
import io
import json
import shutil
import stat
import sys
import tarfile
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from tests.test_server import server

SCRIPT = '#!/bin/sh\necho \'{"version": "%s"}\'\n'


def bundle(version, exe=None):
    """tar.gz bytes holding codeql/<codeql> that prints `version`."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        data = (SCRIPT % version).encode()
        info = tarfile.TarInfo(f"codeql/{exe or server.CODEQL_EXE}")
        info.size, info.mode = len(data), 0o755
        tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def release(tag="v2.99.0", asset_name="codeql-bundle-osx64.tar.gz", size=123):
    return json.dumps({"tag_name": tag, "published_at": "2026-12-01T00:00:00Z",
                       "assets": [{"name": asset_name, "size": size, "browser_download_url": "https://example.invalid/x", "digest": "sha256:" + "0" * 64}]}).encode()


class Resp(io.BytesIO):
    pass


@unittest.skipIf(sys.platform == "win32", "uses shell-script stand-ins for codeql")
class CliManagement(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cli-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for name, value in (("CLI_DIR", self.tmp / "cli"), ("COMMON_CACHE", self.tmp / "cache"), ("IS_WIN", False)):
            m = mock.patch.object(server, name, value)
            m.start()
            self.addCleanup(m.stop)
        for name, value in (("gh_token", lambda: None), ("bundle_asset_name", lambda: "codeql-bundle-osx64.tar.gz")):
            m = mock.patch.object(server, name, value)
            m.start()
            self.addCleanup(m.stop)
        old = dict(server.state)
        self.addCleanup(server.state.update, old)
        server.state.update(latest=None, latest_checked=0.0, latest_error=None)
        server._version_cache.clear()
        self.addCleanup(server._version_cache.clear)

    def set_latest(self, version, payload):
        server.state["latest"] = {"version": version, "tag": "v" + version, "published": None,
                                  "asset": {"name": "codeql-bundle-osx64.tar.gz", "size": len(payload), "browser_download_url": "https://example.invalid/b",
                                            "digest": "sha256:" + hashlib.sha256(payload).hexdigest()}}

    def job(self):
        return server.Job("cli-update", "t")

    # ── release check ──
    def test_check_latest_reads_version_and_platform_asset(self):
        with mock.patch.object(server.urllib.request, "urlopen", return_value=Resp(release("v2.99.0"))):
            server.check_latest()
        self.assertEqual(server.state["latest"]["version"], "2.99.0")
        self.assertEqual(server.state["latest"]["asset"]["name"], "codeql-bundle-osx64.tar.gz")
        self.assertIsNone(server.state["latest_error"])

    def test_check_latest_survives_offline_and_bad_answers(self):
        with mock.patch.object(server.urllib.request, "urlopen", side_effect=urllib.error.URLError("offline")):
            info = server.check_latest()
        self.assertIn("offline", info["latest_error"])
        self.assertIsNone(info["latest"])
        with mock.patch.object(server.urllib.request, "urlopen", return_value=Resp(release("nightly"))):
            self.assertIn("unexpected release tag", server.check_latest()["latest_error"])

    def test_missing_asset_for_this_platform_means_no_download(self):
        with mock.patch.object(server.urllib.request, "urlopen", return_value=Resp(release(asset_name="codeql-bundle-win64.tar.gz"))):
            info = server.check_latest()
        self.assertEqual(info["latest"], "2.99.0")
        self.assertIsNone(info["asset"])
        with self.assertRaises(RuntimeError):
            server.install_bundle(self.job())

    def test_update_available_compares_versions_numerically(self):
        with mock.patch.object(server, "managed_bin", lambda: "/x/codeql"), mock.patch.object(server, "cli_version", lambda b: "2.9.0"), \
                mock.patch.object(server.os.path, "realpath", lambda p: p):
            server.state["latest"] = {"version": "2.10.0", "tag": "v2.10.0", "published": None, "asset": None}
            self.assertTrue(server.cli_info()["update_available"])               # 2.10.0 > 2.9.0 (not string order)
            server.state["latest"]["version"] = "2.9.0"
            self.assertFalse(server.cli_info()["update_available"])

    # ── bundle install ──
    def test_install_bundle_downloads_verifies_extracts_and_switches(self):
        payload = bundle("9.9.9")
        self.set_latest("9.9.9", payload)
        with mock.patch.object(server.urllib.request, "urlopen", return_value=Resp(payload)):
            job = self.job()
            server.install_bundle(job)
        self.assertEqual(server.cli_version(server.managed_bin()), "9.9.9")
        self.assertEqual((server.CLI_DIR / "current").resolve(), (server.CLI_DIR / "9.9.9").resolve())
        self.assertEqual([p.name for p in server.CLI_DIR.iterdir() if p.suffix in (".part", ".tmp")], [])        # no leftovers
        self.assertIn("Checksum OK", "\n".join(job.lines))

    def test_checksum_mismatch_discards_the_download_and_keeps_the_old_cli(self):
        good = bundle("1.0.0")
        self.set_latest("1.0.0", good)
        with mock.patch.object(server.urllib.request, "urlopen", return_value=Resp(good)):
            server.install_bundle(self.job())
        tampered = bundle("2.0.0")
        self.set_latest("2.0.0", tampered)
        server.state["latest"]["asset"]["digest"] = "sha256:" + "f" * 64                                         # what GitHub says it is
        with mock.patch.object(server.urllib.request, "urlopen", return_value=Resp(tampered)):
            with self.assertRaisesRegex(RuntimeError, "Checksum mismatch"):
                server.install_bundle(self.job())
        self.assertEqual(server.cli_version(server.managed_bin()), "1.0.0")                                       # still the working one
        self.assertFalse((server.CLI_DIR / "2.0.0").exists())
        self.assertEqual([p.name for p in server.CLI_DIR.glob("*.part")], [])

    def test_keeps_the_new_and_the_previous_version_only(self):
        for v in ("1.0.0", "1.5.0", "2.0.0"):
            (server.CLI_DIR / v / "codeql").mkdir(parents=True)
        payload = bundle("3.0.0")
        self.set_latest("3.0.0", payload)
        with mock.patch.object(server.urllib.request, "urlopen", return_value=Resp(payload)):
            server.install_bundle(self.job())
        self.assertEqual(sorted(p.name for p in server.CLI_DIR.iterdir() if p.name[0].isdigit()), ["2.0.0", "3.0.0"])

    def test_refuses_to_start_without_enough_disk(self):
        payload = bundle("3.0.0")
        self.set_latest("3.0.0", payload)
        server.state["latest"]["asset"]["size"] = 1 << 30
        with mock.patch.object(server.shutil, "disk_usage", return_value=mock.Mock(free=1 << 20)), \
                mock.patch.object(server.urllib.request, "urlopen") as opened:
            with self.assertRaisesRegex(RuntimeError, "Not enough free disk space"):
                server.install_bundle(self.job())
        opened.assert_not_called()                                                                              # nothing was downloaded

    def test_cancel_during_download_leaves_nothing_behind(self):
        payload = bundle("3.0.0")
        self.set_latest("3.0.0", payload)
        job = self.job()
        job.cancelled = True
        with mock.patch.object(server.urllib.request, "urlopen", return_value=Resp(payload)):
            with self.assertRaisesRegex(RuntimeError, "cancelled"):
                server.install_bundle(job)
        self.assertFalse((server.CLI_DIR / "current").exists())

    # ── update dispatch ──
    def test_update_cli_picks_brew_download_or_refuses(self):
        info = {"updater": "brew"}
        with mock.patch.object(server, "cli_info", lambda: info), mock.patch.object(server, "check_latest"), \
                mock.patch.object(server, "run_cmd") as run, mock.patch.object(server, "install_bundle") as install:
            server.update_cli(self.job())
            run.assert_called_once()
            self.assertEqual(run.call_args[0][1], ["brew", "upgrade", "--cask", "codeql"])
            install.assert_not_called()
            info["updater"] = "download"
            server.update_cli(self.job())
            install.assert_called_once()
            info["updater"] = None
            with self.assertRaisesRegex(RuntimeError, "cannot be updated from here"):
                server.update_cli(self.job())

    # ── bootstrap from an installed CLI ──
    def test_bootstrap_copies_the_installed_cli_and_its_packs(self):
        installed = self.tmp / "installed" / "codeql"
        installed.mkdir(parents=True)
        exe = installed / "codeql"
        exe.write_text(SCRIPT % "7.7.7", encoding="utf-8")
        exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
        home = self.tmp / "home"
        (home / ".codeql" / "packages" / "codeql").mkdir(parents=True)
        (home / ".codeql" / "packages" / "codeql" / "pack.txt").write_text("p", encoding="utf-8")
        with mock.patch.object(server, "system_bin", lambda: str(exe)), mock.patch("pathlib.Path.home", return_value=home):
            server.bootstrap_from_system(log=lambda *_: None)
        self.assertEqual(server.cli_version(server.managed_bin()), "7.7.7")
        self.assertTrue((server.COMMON_CACHE / "packages" / "codeql" / "pack.txt").exists())
        self.assertTrue(exe.exists())                                                                             # the original is untouched


if __name__ == "__main__":
    unittest.main()
