import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

from open_e.tunnel import Tunnel, install_hint


def fake(tmp, body):
    """A stand-in for cloudflared: a Python script that ignores its arguments."""
    path = Path(tmp) / "fake_cloudflared.py"
    path.write_text(textwrap.dedent(body))
    return [sys.executable, str(path)]


READY = """
    import sys, time
    sys.stderr.write("INF Requesting new quick Tunnel\\n")
    sys.stderr.write("INF |  https://quiet-owl-fake.trycloudflare.com  |\\n")
    sys.stderr.flush()
    time.sleep(60)
"""

NOISY_CRASH = """
    import sys
    sys.stderr.write("2026-12-26T00:20:07Z INF Thank you for trying Cloudflare Tunnel. Long legal text\\n")
    sys.stderr.write("2026-12-26T00:20:07Z INF Requesting new quick Tunnel on trycloudflare.com...\\n")
    sys.stderr.write("failed to request quick Tunnel: tls: failed to verify certificate\\n")
    sys.exit(1)
"""

CRASH = """
    import sys
    sys.stderr.write("ERR failed to parse config.yml\\n")
    sys.exit(1)
"""


def wait_for(pred, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


class TunnelTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_publishes_url_and_stop_kills_the_process(self):
        t = Tunnel(8765, fake(self.tmp.name, READY))
        t.start()
        try:
            self.assertTrue(wait_for(lambda: t.state == "ready"))
            self.assertEqual(t.url, "https://quiet-owl-fake.trycloudflare.com")
        finally:
            t.stop()
        self.assertIsNotNone(t._proc.poll())

    def test_immediate_crash_is_an_error_with_the_reason(self):
        t = Tunnel(8765, fake(self.tmp.name, CRASH))
        t.start()
        try:
            self.assertTrue(wait_for(lambda: t.state == "error"))
            self.assertIn("config.yml", t.detail)
            self.assertIsNone(t.url)
        finally:
            t.stop()

    def test_crash_detail_is_the_failure_line_not_the_whole_log(self):
        t = Tunnel(8765, fake(self.tmp.name, NOISY_CRASH))
        t.start()
        try:
            self.assertTrue(wait_for(lambda: t.state == "error"))
            self.assertEqual(t.detail, "failed to request quick Tunnel: tls: failed to verify certificate")
        finally:
            t.stop()

    def test_missing_binary_is_an_error(self):
        with mock.patch("open_e.tunnel.find_binary", return_value=None):
            t = Tunnel(8765)
        t.start()
        self.assertEqual(t.state, "error")
        self.assertIn("not found", t.detail)

    def test_install_hints(self):
        self.assertEqual(install_hint("darwin"), "brew install cloudflared")
        self.assertEqual(install_hint("win32"), "winget install Cloudflare.cloudflared")
        self.assertIn("github.com/cloudflare/cloudflared", install_hint("linux"))
