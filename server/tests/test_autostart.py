import unittest
from pathlib import PurePosixPath

from open_e import autostart

CMD = ["/usr/bin/python3", "-m", "open_e", "--port", "8765"]
CWD = PurePosixPath("/opt/office track")  # posix on every OS so assertions are stable


class AutostartTest(unittest.TestCase):
    def test_plist_has_args_and_workdir(self):
        xml = autostart.render_plist(CMD, CWD)
        self.assertIn("<string>com.open_e.server</string>", xml)
        self.assertIn("<string>-m</string><string>open_e</string>", xml)
        self.assertIn("<string>/opt/office track</string>", xml)
        self.assertIn("<key>RunAtLoad</key><true/>", xml)

    def test_systemd_unit_quotes_paths(self):
        unit = autostart.render_unit(CMD, CWD)
        self.assertIn('WorkingDirectory=/opt/office track', unit)
        self.assertIn('ExecStart="/usr/bin/python3" "-m" "open_e"', unit)
        self.assertIn("WantedBy=default.target", unit)

    def test_windows_bat(self):
        bat = autostart.render_bat(CMD, CWD)
        self.assertIn('cd /d "/opt/office track"', bat)
        self.assertIn('start "" "/usr/bin/python3" -m open_e --port 8765', bat)
