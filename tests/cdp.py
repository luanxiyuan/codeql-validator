"""Minimal Chrome DevTools Protocol client over `--remote-debugging-pipe` (standard library only; POSIX only).

Used by tests/test_ui_interactive.py and for taking screenshots while developing the UI:

    with Browser(find_browser()) as b:
        page = b.open("http://127.0.0.1:8765/", width=1320, height=880)
        page.wait_for("document.querySelectorAll('.alert').length > 0")
        page.type_into("#ruleInput", "sensitive"); page.press("Enter")
        print(page.eval("document.querySelector('#verdict').innerText"))
        page.screenshot("/tmp/shot.png")

Pipe transport = no websocket library needed. Windows' Chrome uses different handles for it, so tests that need this skip there.
"""
import base64
import json
import os
import select
import subprocess
import sys
import tempfile
import time

SUPPORTED = os.name == "posix"


class CDPError(RuntimeError):
    pass


class Browser:
    def __init__(self, binary, extra_args=()):
        if not SUPPORTED:
            raise CDPError("--remote-debugging-pipe is only wired up for POSIX")
        self.profile = tempfile.mkdtemp(prefix="cv-cdp-")
        cmd_r, self._cmd_w = os.pipe()          # we write → browser fd 3
        self._resp_r, resp_w = os.pipe()        # browser fd 4 → we read

        def child():                            # runs in the child before exec
            os.dup2(cmd_r, 3)
            os.dup2(resp_w, 4)
        self.proc = subprocess.Popen(
            [binary, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check", f"--user-data-dir={self.profile}",
             "--remote-debugging-pipe", "--hide-scrollbars", *extra_args, "about:blank"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, pass_fds=(3, 4), preexec_fn=child)
        os.close(cmd_r)
        os.close(resp_w)
        self._buf = b""
        self._id = 0
        self.events = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        try:
            self.proc.terminate()
            self.proc.wait(timeout=10)
        except Exception:  # noqa: BLE001
            self.proc.kill()
        for fd in (self._cmd_w, self._resp_r):
            try:
                os.close(fd)
            except OSError:
                pass
        import shutil
        shutil.rmtree(self.profile, ignore_errors=True)

    # ── transport ──
    def _read_message(self, timeout):
        deadline = time.time() + timeout
        while b"\0" not in self._buf:
            left = deadline - time.time()
            if left <= 0:
                return None
            ready, _, _ = select.select([self._resp_r], [], [], left)
            if ready:
                chunk = os.read(self._resp_r, 1 << 16)
                if not chunk:
                    raise CDPError("browser closed the pipe")
                self._buf += chunk
        raw, _, self._buf = self._buf.partition(b"\0")
        return json.loads(raw)

    def call(self, method, params=None, session=None, timeout=30):
        self._id += 1
        msg = {"id": self._id, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        os.write(self._cmd_w, json.dumps(msg).encode() + b"\0")
        end = time.time() + timeout
        while True:
            m = self._read_message(max(0.01, end - time.time()))
            if m is None:
                raise CDPError(f"timeout waiting for {method}")
            if m.get("id") == self._id:
                if "error" in m:
                    raise CDPError(f"{method}: {m['error']}")
                return m.get("result", {})
            if "method" in m:
                self.events.append(m)

    def open(self, url, width=1320, height=880, dark=False):
        target = self.call("Target.createTarget", {"url": "about:blank"})["targetId"]
        session = self.call("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
        page = Page(self, session)
        page.target = target
        for domain in ("Page", "Runtime"):
            self.call(f"{domain}.enable", session=session)
        self.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False}, session)
        if dark:
            self.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-color-scheme", "value": "dark"}]}, session)
        self.call("Page.navigate", {"url": url}, session)
        page.wait_for("document.readyState === 'complete'")
        return page


class Page:
    def __init__(self, browser, session):
        self.b, self.session = browser, session

    def eval(self, expr, timeout=30):
        r = self.b.call("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True}, self.session, timeout)
        if "exceptionDetails" in r:
            raise CDPError("JS exception: " + json.dumps(r["exceptionDetails"].get("exception", {}).get("description", r["exceptionDetails"]))[:300])
        return r["result"].get("value")

    def wait_for(self, expr, timeout=15):
        end = time.time() + timeout
        last = None
        while time.time() < end:
            try:
                last = self.eval(expr, timeout=5)
            except CDPError as e:
                last = str(e)
            if last is True:
                return
            time.sleep(0.1)
        raise CDPError(f"condition not met within {timeout}s: {expr} (last value: {last!r})")

    def js_errors(self):
        """Uncaught exceptions and console.error messages seen so far."""
        out = []
        for e in self.b.events:
            p = e.get("params", {})
            if e["method"] == "Runtime.exceptionThrown":
                d = p.get("exceptionDetails", {})
                out.append(d.get("exception", {}).get("description") or d.get("text", "exception"))
            elif e["method"] == "Runtime.consoleAPICalled" and p.get("type") == "error":
                out.append(" ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", [])))
        return out

    def click(self, selector):
        self.eval(f"document.querySelector({json.dumps(selector)}).click()")

    def type_into(self, selector, text):
        """Focus the element and type like a user (real input events, so autocomplete handlers run)."""
        self.eval(f"(() => {{ const e = document.querySelector({json.dumps(selector)}); e.focus(); e.select && e.select(); }})()")
        self.b.call("Input.insertText", {"text": text}, self.session)

    def press(self, key):
        codes = {"Enter": 13, "ArrowDown": 40, "ArrowUp": 38, "Escape": 27}
        base = {"key": key, "code": key, "windowsVirtualKeyCode": codes[key], "nativeVirtualKeyCode": codes[key]}
        self.b.call("Input.dispatchKeyEvent", {"type": "rawKeyDown", **base, **({"text": "\r"} if key == "Enter" else {})}, self.session)
        self.b.call("Input.dispatchKeyEvent", {"type": "keyUp", **base}, self.session)

    def reload(self):
        """Reload and wait until the NEW document is there (a marker set on the old one must have disappeared)."""
        self.eval("window.__before_reload = true")
        self.eval("location.reload()")
        self.wait_for("window.__before_reload === undefined && document.readyState === 'complete'")

    def close(self):
        self.b.call("Target.closeTarget", {"targetId": self.target})

    def text(self, selector):
        return self.eval(f"(document.querySelector({json.dumps(selector)}) || {{}}).innerText || ''")

    def screenshot(self, path):
        data = self.b.call("Page.captureScreenshot", {"format": "png"}, self.session)["data"]
        with open(path, "wb") as f:
            f.write(base64.b64decode(data))
        return path


if __name__ == "__main__":
    sys.exit("library module; see tests/test_ui_interactive.py")
