"""python3 -m open_e"""
import argparse
import os
import sys

from . import VERSION, autostart, config, tunnel
from .server import OfficeServer

BANNER = """\
open_E {v} is on the clock.
  Server        http://127.0.0.1:{port}
  Mode          {mode}: {mode_note}
  Data          {data}
  Extension     chrome://extensions → Developer mode → Load unpacked → ./extension
                then click the toolbar icon to pair.
  Ctrl+C to clock out.
"""


MODE_NOTE = {
    "local": "tracks opens on this computer only. Switch in the extension's Settings.",
    "tunnel": "free Cloudflare quick tunnel, no account. The address changes on every restart.",
}


def main(argv=None):
    p = argparse.ArgumentParser(prog="open_e", description="Local-first email tracker.")
    p.add_argument("--port", type=int, default=int(os.environ.get("OPEN_E_PORT", "8765")))
    p.add_argument("--mode", choices=("local", "tunnel"),
                   help="where new memos point (saved for next time; the extension can switch too)")
    p.add_argument("--repair", action="store_true", help="let the extension pair again")
    p.add_argument("--install-autostart", action="store_true")
    p.add_argument("--uninstall-autostart", action="store_true")
    a = p.parse_args(argv)

    if a.install_autostart:
        print(autostart.install(a.port))
        return 0
    if a.uninstall_autostart:
        print(autostart.uninstall())
        return 0

    d = config.data_dir()
    cfg = config.load(d)
    if a.repair:
        cfg["paired"] = False
        print("Pairing re-opened. Click the open_E toolbar icon.")
    if a.mode:
        cfg["mode"] = a.mode
    if a.repair or a.mode:
        config.save(d, cfg)

    try:
        srv = OfficeServer(("127.0.0.1", a.port), d)
    except OSError as e:
        print("Can't open port %d (%s). Is open_E already running?" % (a.port, e))
        return 1
    print(BANNER.format(v=VERSION, port=a.port, mode=srv.mode,
                        mode_note=MODE_NOTE[srv.mode], data=d))
    if srv.mode == "tunnel" and not srv.tunnel.binary:
        print("  cloudflared not found. Install it: %s\n" % tunnel.install_hint())
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nClocked out.")
    finally:
        srv.server_close()
        srv.db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
