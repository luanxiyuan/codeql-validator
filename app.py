#!/usr/bin/env python3
"""CodeQL Validator desktop client: a native window around the built-in local server (no browser involved)."""
import argparse
import os
import subprocess
import sys
import threading
import time

import webview

import server


class Api:
    """Methods callable from the page as window.pywebview.api.<name>()."""

    def __init__(self):
        self.window = None

    def copy_text(self, text):
        """Put text on the system clipboard (reliable inside the web view)."""
        if sys.platform == "win32":
            return copy_windows(text)
        if sys.platform == "darwin":
            subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=False)
            return True
        for cmd in (["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "-ib"]):
            try:
                subprocess.run(cmd, input=text.encode("utf-8"), check=True)
                return True
            except (OSError, subprocess.SubprocessError):
                continue
        return False

    def pick_folder(self):
        kind = webview.FileDialog.FOLDER if hasattr(webview, "FileDialog") else webview.FOLDER_DIALOG
        picked = self.window.create_file_dialog(kind)
        return picked[0] if picked else None


def copy_windows(text):
    """Unicode text to the Windows clipboard via the Win32 API (no console window, no external tool). Returns False on any failure."""
    import ctypes
    from ctypes import wintypes
    k32, u32 = ctypes.windll.kernel32, ctypes.windll.user32
    k32.GlobalAlloc.restype = wintypes.HGLOBAL
    k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    u32.OpenClipboard.argtypes = [wintypes.HWND]
    u32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    u32.SetClipboardData.restype = wintypes.HANDLE      # a 64-bit handle must not be truncated to int
    data = (text + "\0").encode("utf-16-le")
    h = k32.GlobalAlloc(0x0002, len(data))              # GMEM_MOVEABLE
    if not h:
        return False
    ptr = k32.GlobalLock(h)
    if not ptr:
        k32.GlobalFree(h)
        return False
    ctypes.memmove(ptr, data, len(data))
    k32.GlobalUnlock(h)
    for _ in range(10):                                 # the clipboard may be briefly held by another process
        if u32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        k32.GlobalFree(h)
        return False
    try:
        u32.EmptyClipboard()
        if u32.SetClipboardData(13, h):                 # CF_UNICODETEXT; on success the system owns the memory
            return True
        k32.GlobalFree(h)
        return False
    finally:
        u32.CloseClipboard()


def set_macos_app_name(name):
    """Show the app name instead of 'Python' in the menu bar."""
    if sys.platform != "darwin":
        return
    try:
        from Foundation import NSBundle
        info = NSBundle.mainBundle().infoDictionary()
        info["CFBundleName"] = name
    except Exception:  # noqa: BLE001 - cosmetic only
        pass


def import_login_env():
    """Apps started from Finder/Dock get a bare environment; load PATH, JAVA_HOME, ANDROID_HOME... from the login shell."""
    shell = os.environ.get("SHELL", "/bin/zsh")
    try:
        out = subprocess.run([shell, "-ilc", "env -0"], capture_output=True, timeout=20, stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.SubprocessError):
        out = b""
    for item in out.split(b"\0"):
        key, _, value = item.decode(errors="replace").partition("=")
        if key and key not in ("PWD", "OLDPWD", "SHLVL", "_") and (key == "PATH" or key not in os.environ):
            os.environ[key] = value
    extra = ["/opt/homebrew/bin", "/usr/local/bin"]
    os.environ["PATH"] = os.pathsep.join(extra + [p for p in os.environ.get("PATH", "").split(os.pathsep) if p and p not in extra])


CLOSE_MESSAGE = "A scan or CodeQL update is still running. Quit and stop it?"


def guard_close(window):
    """pywebview calls this just before closing the window and, afterwards, shows its own native confirmation dialog on the main thread
    if window.confirm_close is set (both the Cocoa and WinForms back ends read it after the handlers ran). So: ask only while a job runs."""
    window.confirm_close = server.job_running()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=0 if server.FROZEN else 8765)   # 0 = any free port (the packaged app)
    ap.add_argument("--width", type=int, default=1320)
    ap.add_argument("--height", type=int, default=880)
    args = ap.parse_args()
    if server.FROZEN and sys.platform != "win32":   # a login shell can take a while to start; do it in the background so the window opens at once (Windows GUI apps already inherit the user's environment)
        server.ENV_READY.clear()
        threading.Thread(target=lambda: (import_login_env(), server.ENV_READY.set()), daemon=True).start()
    server.DATA.mkdir(parents=True, exist_ok=True)
    httpd = server.make_server(args.port)
    args.port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    set_macos_app_name("CodeQL Validator")
    if sys.platform == "win32":   # own taskbar identity/icon instead of python.exe's
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("com.local.codeql-validator")
        except Exception:  # noqa: BLE001 - cosmetic only
            pass
    api = Api()
    api.window = webview.create_window("CodeQL Validator", f"http://127.0.0.1:{args.port}/", js_api=api,
                                       width=args.width, height=args.height, min_size=(960, 640))
    api.window.events.closing += guard_close
    webview.start(localization={"global.quitConfirmation": CLOSE_MESSAGE})          # blocks until the window is closed
    server.cancel_job()      # do not leave a scan running without a UI
    httpd.shutdown()
    sys.exit(0)


if __name__ == "__main__":
    main()
