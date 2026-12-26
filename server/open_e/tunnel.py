"""Supervisor for a Cloudflare quick tunnel (Tunnel mode). Free, no account.

Quick tunnels are documented by Cloudflare as testing/development only, capped at
200 in-flight requests, and the URL changes on every start.
"""
import re
import shutil
import subprocess
import sys
import threading
import time

URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


def find_binary():
    exe = shutil.which("cloudflared")
    return [exe] if exe else None


def install_hint(platform=None):
    platform = platform or sys.platform
    if platform == "darwin":
        return "brew install cloudflared"
    if platform.startswith("win"):
        return "winget install Cloudflare.cloudflared"
    return "Download cloudflared from https://github.com/cloudflare/cloudflared/releases (or your package manager)"


class Tunnel:
    """Runs `cloudflared tunnel --url ...` and publishes the URL it prints.

    state: "starting" | "ready" | "error". If the process dies within 5 s of launch
    (for example a stray ~/.cloudflared/config.yml), we stop and report why instead of
    looping. If a working tunnel drops later, we restart it with backoff.
    """

    def __init__(self, port, binary=None):
        self.port = port
        self.binary = binary or find_binary()
        self.url = None
        self.state = "starting"
        self.detail = ""
        self._proc = None
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        if not self.binary:
            self.state, self.detail = "error", "cloudflared not found"
            return
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.kill()
        if self._thread is not None:
            self._thread.join(timeout=6)

    def _run(self):
        delay = 1
        cmd = list(self.binary) + [
            "tunnel", "--url", "http://127.0.0.1:%d" % self.port, "--no-autoupdate",
        ]
        while not self._stop.is_set():
            self.url, self.state = None, "starting"
            started = time.monotonic()
            tail = []
            try:
                self._proc = subprocess.Popen(
                    cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE, universal_newlines=True, bufsize=1,
                )
            except OSError as e:
                self.state, self.detail = "error", str(e)
                return
            for line in self._proc.stderr:  # keeps draining for the life of the process
                tail = (tail + [line.strip()])[-3:]
                match = URL_RE.search(line)
                if match and not self.url:
                    self.url, self.state, self.detail = match.group(0), "ready", ""
            self._proc.wait()
            self._proc.stderr.close()
            if self._stop.is_set():
                return
            self.url = None
            if time.monotonic() - started < 5:
                self.state = "error"
                last = next((t for t in reversed(tail) if t), "")
                last = re.sub(r"^\S+Z\s+(INF|ERR|WRN)\s+", "", last)   # drop "2026-…Z ERR "
                self.detail = last[:300] or "cloudflared exited immediately"
                return
            self.state, self.detail = "starting", "Tunnel dropped, reconnecting…"
            self._stop.wait(delay)
            delay = min(delay * 2, 30)
