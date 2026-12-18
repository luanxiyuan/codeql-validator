"""app.py without a GUI: the pywebview module is replaced by a mock, so this runs anywhere (including CI without pywebview installed)."""
import sys
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.test_server import server


def load_app():
    with mock.patch.dict(sys.modules, {"webview": mock.MagicMock()}):
        sys.modules.pop("app", None)
        import app
        return app


class CloseGuard(unittest.TestCase):
    def test_no_confirmation_without_a_running_job(self):
        app = load_app()
        window = SimpleNamespace(confirm_close=True)
        with mock.patch.object(server, "current_job", None):
            self.assertIsNone(app.guard_close(window))              # never returns False: closing is not cancelled by us
        self.assertFalse(window.confirm_close)

    def test_confirmation_while_a_scan_is_running(self):
        app = load_app()
        window = SimpleNamespace(confirm_close=False)
        job = server.Job("scan", "t")
        with mock.patch.object(server, "current_job", job):
            app.guard_close(window)
            self.assertTrue(window.confirm_close)
            job.status = "succeeded"                                  # finished meanwhile: no question any more
            app.guard_close(window)
            self.assertFalse(window.confirm_close)

    def test_message_names_what_will_be_stopped(self):
        self.assertIn("still running", load_app().CLOSE_MESSAGE)

    def test_job_running_helper(self):
        job = server.Job("scan", "t")
        with mock.patch.object(server, "current_job", job):
            self.assertTrue(server.job_running())
            job.status = "failed"
            self.assertFalse(server.job_running())
        with mock.patch.object(server, "current_job", None):
            self.assertFalse(server.job_running())


class Clipboard(unittest.TestCase):
    def test_non_windows_copy_text_uses_pbcopy_on_mac(self):
        app = load_app()
        with mock.patch.object(app.sys, "platform", "darwin"), mock.patch.object(app.subprocess, "run") as run:
            self.assertTrue(app.Api().copy_text("héllo ✓"))
        self.assertEqual(run.call_args[0][0], ["pbcopy"])
        self.assertEqual(run.call_args[1]["input"], "héllo ✓".encode("utf-8"))


if __name__ == "__main__":
    unittest.main()
