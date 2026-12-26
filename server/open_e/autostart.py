"""Start open_E at login: launchd (macOS), systemd --user (Linux), Startup folder (Windows)."""
import os
import subprocess
import sys
from html import escape
from pathlib import Path

LABEL = "com.open_e.server"
SERVER_DIR = Path(__file__).resolve().parent.parent


def command(port):
    exe = Path(sys.executable)
    if sys.platform.startswith("win") and exe.with_name("pythonw.exe").exists():
        exe = exe.with_name("pythonw.exe")  # no console window
    return [str(exe), "-m", "open_e", "--port", str(port)]


def render_plist(cmd, cwd):
    args = "".join("<string>%s</string>" % escape(a) for a in cmd)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        '<plist version="1.0"><dict>\n'
        "<key>Label</key><string>%s</string>\n"
        "<key>ProgramArguments</key><array>%s</array>\n"
        "<key>WorkingDirectory</key><string>%s</string>\n"
        "<key>RunAtLoad</key><true/>\n"
        "<key>KeepAlive</key><true/>\n"
        "</dict></plist>\n" % (LABEL, args, escape(str(cwd)))
    )


def render_unit(cmd, cwd):
    exec_start = " ".join('"%s"' % a for a in cmd)
    return (
        "[Unit]\nDescription=open_E local email tracker\n\n"
        "[Service]\nWorkingDirectory=%s\nExecStart=%s\nRestart=on-failure\n\n"
        "[Install]\nWantedBy=default.target\n" % (cwd, exec_start)
    )


def render_bat(cmd, cwd):
    exe, rest = cmd[0], " ".join(cmd[1:])
    return '@echo off\r\ncd /d "%s"\r\nstart "" "%s" %s\r\n' % (cwd, exe, rest)


def _paths():
    if sys.platform == "darwin":
        return Path.home() / "Library" / "LaunchAgents" / (LABEL + ".plist")
    if sys.platform.startswith("win"):
        return (Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu"
                / "Programs" / "Startup" / "open_e.bat")
    return Path.home() / ".config" / "systemd" / "user" / "open_e.service"


def install(port):
    path, cmd = _paths(), command(port)
    path.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin":
        path.write_text(render_plist(cmd, SERVER_DIR), encoding="utf-8")
        subprocess.run(["launchctl", "load", "-w", str(path)], check=False)
    elif sys.platform.startswith("win"):
        path.write_text(render_bat(cmd, SERVER_DIR), encoding="utf-8")
    else:
        path.write_text(render_unit(cmd, SERVER_DIR), encoding="utf-8")
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=False)
        subprocess.run(["systemctl", "--user", "enable", "--now", "open_e.service"], check=False)
    return "Autostart installed: %s" % path


def uninstall():
    path = _paths()
    if sys.platform == "darwin" and path.exists():
        subprocess.run(["launchctl", "unload", "-w", str(path)], check=False)
    elif not sys.platform.startswith("win") and sys.platform != "darwin":
        subprocess.run(["systemctl", "--user", "disable", "--now", "open_e.service"], check=False)
    if path.exists():
        path.unlink()
        return "Autostart removed: %s" % path
    return "No autostart entry found."
