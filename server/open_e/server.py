"""HTTP layer: public pixel/link routes, the extension's JSON API, and mode state."""
import hmac
import json
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import VERSION, config, core, gif, tunnel
from .db import DB
from .pages import GONE_PAGE, NOT_FOUND_PAGE

NO_STORE = "no-store, no-cache, must-revalidate, private"
HTML = "text/html; charset=utf-8"
MODES = ("local", "tunnel")  # "relay" arrives in v1.1
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "[::1]")


class OfficeServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, addr, data_dir, stream_seconds=30.0, max_streams=32, cloudflared=None):
        super().__init__(addr, Handler)
        self.data_dir = Path(data_dir)
        self.cfg = config.load(self.data_dir)
        self.cfg_lock = threading.Lock()
        self.db = DB(self.data_dir / "open_e.db")
        self.stream_seconds = stream_seconds
        self.streams = threading.BoundedSemaphore(max_streams)
        self.cloudflared = cloudflared  # test hook: a command list standing in for cloudflared
        self.tunnel = None
        self.apply_mode()

    # ---- mode state --------------------------------------------------------

    @property
    def mode(self):
        return self.cfg.get("mode", "local")

    @property
    def base_url(self):
        """Where new memos point. None while the tunnel has no URL yet."""
        if self.mode == "tunnel":
            return self.tunnel.url if self.tunnel else None
        url = self.cfg.get("public_base_url") or "http://127.0.0.1:%d" % self.server_address[1]
        return url.rstrip("/")

    @property
    def meter_on(self):
        """The attention meter trickles the pixel and times the disconnect. Through a tunnel
        we can't tell when the reader closes the email, so it stays off unless opted in."""
        return self.mode == "local" or bool(self.cfg.get("attention_meter"))

    def apply_mode(self):
        if self.tunnel is not None:
            self.tunnel.stop()
            self.tunnel = None
        if self.mode == "tunnel":
            self.tunnel = tunnel.Tunnel(self.server_address[1], self.cloudflared)
            self.tunnel.start()

    def mode_status(self):
        base = self.base_url
        if self.mode == "tunnel":
            t = self.tunnel
            state, detail = (t.state, t.detail) if t else ("error", "Tunnel is not running.")
            if state == "ready":
                detail = "Live. The address changes every time the tunnel restarts."
        else:
            state = "ready"
            detail = ("Using your custom address." if self.cfg.get("public_base_url")
                      else "Tracks opens on this computer only.")
        out = {"mode": self.mode, "state": state, "detail": detail, "base_url": base,
               "custom_base_url": self.cfg.get("public_base_url"),
               "shield_bases": core.known_bases(self.db, base)}
        if state == "error" and "not found" in detail:
            out["install_cmd"] = tunnel.install_hint()
        return out

    def save_cfg(self):
        config.save(self.data_dir, self.cfg)

    def log_exc(self):
        try:
            with open(str(self.data_dir / "server.log"), "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + traceback.format_exc() + "\n")
        except OSError:
            pass

    def server_close(self):
        if self.tunnel is not None:
            self.tunnel.stop()
        super().server_close()


def _num(v):
    return float(v) if v not in (None, "") else None


def _int(v):
    return int(v) if v not in (None, "") else None


class Handler(BaseHTTPRequestHandler):
    server_version = "open_E/" + VERSION

    def log_message(self, fmt, *args):  # keep the terminal quiet
        pass

    # ---- plumbing ----------------------------------------------------------

    def _cors(self):
        origin = self.headers.get("Origin", "")
        if origin.startswith("chrome-extension://"):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Open-E-Key")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Vary", "Origin")

    def _send(self, code, body=b"", ctype="application/json", headers=None):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", NO_STORE)
        self._cors()
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj))

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 64000:
            raise ValueError("request too large")
        return json.loads(self.rfile.read(n) or b"{}")

    def _ip(self):
        """The reader's real IP. Behind a tunnel the TCP peer is always loopback, so we
        trust CF-Connecting-IP, but only from a loopback peer (remote clients can't forge it)."""
        peer = self.client_address[0]
        if peer in ("127.0.0.1", "::1"):
            forwarded = (self.headers.get("CF-Connecting-IP") or "").strip()
            if forwarded:
                return forwarded[:64]
        return peer

    def _is_admin_request(self):
        """The admin API is for this computer only. Tunnel traffic also arrives from
        loopback, so check the Host header and refuse anything carrying Cloudflare headers."""
        host = self.headers.get("Host", "").strip().lower()
        host = host.split("]")[0] + "]" if host.startswith("[") else host.split(":")[0]
        if host not in LOOPBACK_HOSTS:
            return False
        return not any(k.lower().startswith("cf-") for k in self.headers.keys())

    def _ua(self):
        return self.headers.get("User-Agent", "")

    # ---- routing -----------------------------------------------------------

    def do_OPTIONS(self):
        self._send(204, b"", "text/plain")

    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    def _route(self, method):
        url = urlparse(self.path)
        path, qs = url.path, parse_qs(url.query)
        try:
            if method == "GET" and path.startswith("/p/") and path.endswith(".gif"):
                return self._pixel(path[3:-4])
            if method == "GET" and path.startswith("/l/"):
                return self._link(path[3:])
            if path.startswith("/api/") and not self._is_admin_request():
                return self._json(403, {"error": "The admin API is only available on this computer."})
            if path == "/api/health":
                return self._json(200, {"ok": True, "version": VERSION})
            if path == "/api/pair" and method == "GET":
                return self._pair()
            if path.startswith("/api/"):
                key = self.headers.get("X-Open-E-Key", "")
                if not hmac.compare_digest(key.encode(), self.server.cfg["secret"].encode()):
                    return self._json(401, {"error": "bad key"})
                return self._api(method, path, qs)
            return self._send(404, NOT_FOUND_PAGE, HTML)
        except (BrokenPipeError, ConnectionResetError):
            return
        except ValueError as e:
            return self._json(400, {"error": str(e)})
        except Exception:
            self.server.log_exc()
            return self._json(500, {"error": "internal error, see ~/.open_e/server.log"})

    # ---- public routes -----------------------------------------------------

    def _pixel(self, tid):
        srv = self.server
        ev = None
        try:
            tracker = None
            if core.valid_id(srv.cfg["relay_secret"], tid):
                tracker = core.get_tracker(srv.db, tid)
            if tracker:
                ev = core.record_event(srv.db, srv.cfg, tracker, "open", self._ip(), self._ua())
        except Exception:
            srv.log_exc()
        streamable = (ev and ev["verdict"] == "human" and srv.stream_seconds > 0
                      and srv.meter_on)
        if not streamable or not srv.streams.acquire(blocking=False):
            return self._send(200, gif.PIXEL, "image/gif")
        try:
            self._stream(ev["id"])
        finally:
            srv.streams.release()

    def _stream(self, event_id):
        """Attention meter: trickle the padded GIF and time how long the client stays."""
        srv = self.server
        body = gif.PADDED
        head, rest = body[:gif.STREAM_SPLIT], body[gif.STREAM_SPLIT:]
        interval = srv.stream_seconds / len(rest)
        self.send_response(200)
        self.send_header("Content-Type", "image/gif")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", NO_STORE)
        self.end_headers()
        start = time.monotonic()
        try:
            self.wfile.write(head)
            self.wfile.flush()
            for i in range(len(rest)):
                time.sleep(interval)
                self.wfile.write(rest[i:i + 1])
                self.wfile.flush()
        except OSError:  # client closed the email
            pass
        core.set_dwell(srv.db, event_id, (time.monotonic() - start) * 1000)

    def _link(self, lid):
        srv = self.server
        link = None
        if core.valid_id(srv.cfg["relay_secret"], lid):
            link = core.get_link(srv.db, lid)
        if not link:
            return self._send(404, NOT_FOUND_PAGE, HTML)
        alive, url = core.link_target(srv.db, link)
        if alive:
            tracker = core.get_tracker(srv.db, link["tracker_id"])
            core.record_event(srv.db, srv.cfg, tracker, "click", self._ip(), self._ua(), link_id=lid)
            return self._send(302, b"", "text/plain", {"Location": url})
        if url:
            return self._send(302, b"", "text/plain", {"Location": url})
        return self._send(410, GONE_PAGE, HTML)

    def _pair(self):
        srv = self.server
        # Chrome sends no Origin header on an extension's plain GET (Sec-Fetch-Site: none),
        # so "no Origin" must be allowed. Web pages always carry an Origin or a cross-site marker.
        origin = self.headers.get("Origin")
        if origin is not None:
            allowed = origin.startswith("chrome-extension://")
        else:
            allowed = self.headers.get("Sec-Fetch-Site", "") in ("", "none")
        if not allowed:
            return self._json(403, {"error": "pairing is only open to the extension"})
        with srv.cfg_lock:
            if srv.cfg.get("paired"):
                return self._json(403, {"error": "Already paired. Run: python3 -m open_e --repair"})
            srv.cfg["paired"] = True
            srv.save_cfg()
        return self._json(200, {"secret": srv.cfg["secret"]})

    # ---- JSON API ----------------------------------------------------------

    def _api(self, method, path, qs):
        srv, db = self.server, self.server.db
        parts = path.strip("/").split("/")  # ["api", ...]
        if path == "/api/trackers":
            if method == "GET":
                limit = max(1, min(int(qs.get("limit", ["50"])[0]), 200))
                return self._json(200, {"trackers": core.list_trackers(db, limit, srv.base_url)})
            if method == "POST":
                return self._create(self._body())
        if method == "GET" and len(parts) == 3 and parts[1] == "trackers":
            detail = core.tracker_detail(db, parts[2], srv.base_url)
            return self._json(200, detail) if detail else self._json(404, {"error": "not found"})
        if method == "POST" and len(parts) == 4 and parts[1] == "trackers" and parts[3] == "archive":
            core.archive(db, parts[2])
            return self._json(200, {"ok": True})
        if method == "POST" and len(parts) == 4 and parts[1] == "links" and parts[3] == "revoke":
            core.revoke_link(db, parts[2])
            return self._json(200, {"ok": True})
        if method == "GET" and path == "/api/events":
            upto = core.cursor(db)
            after = qs.get("after", [""])[0]
            events = core.events_between(db, int(after), upto) if after else []
            nudges = core.due_nudges(db) if qs.get("nudges", ["1"])[0] != "0" else []
            return self._json(200, {"events": events, "nudges": nudges, "cursor": upto,
                                    "shield_key": "|".join(core.known_bases(db, srv.base_url))})
        if method == "GET" and path == "/api/awards":
            return self._json(200, core.awards(db))
        if method == "GET" and path == "/api/export.csv":
            return self._send(200, core.export_csv(db), "text/csv; charset=utf-8",
                              {"Content-Disposition": "attachment; filename=open_e.csv"})
        if path == "/api/mode":
            if method == "POST":
                mode = str(self._body().get("mode") or "")
                if mode == "relay":
                    raise ValueError("Relay mode is coming in v1.1.")
                if mode not in MODES:
                    raise ValueError("Unknown mode: %s" % mode[:20])
                with srv.cfg_lock:
                    if mode != srv.mode:
                        srv.cfg["mode"] = mode
                        srv.save_cfg()
                        srv.apply_mode()
            return self._json(200, srv.mode_status())
        if path == "/api/settings":
            if method == "POST":
                if srv.mode != "local":
                    raise ValueError("The custom address only applies in Local mode.")
                url = str(self._body().get("public_base_url") or "").strip().rstrip("/")
                if url and not core.safe_url(url):
                    raise ValueError("Base URL must look like https://host")
                with srv.cfg_lock:
                    srv.cfg["public_base_url"] = url or None
                    srv.save_cfg()
            return self._json(200, {"public_base_url": srv.base_url})
        return self._json(404, {"error": "not found"})

    def _create(self, b):
        srv = self.server
        base = srv.base_url
        if base is None:
            status = srv.mode_status()
            if status["state"] == "error":
                return self._json(409, {"error": "The tunnel isn't running: %s. Fix it or switch to "
                                                 "Local in Settings." % status["detail"]})
            return self._json(409, {"error": "The tunnel is still starting. Try again in a few seconds."})
        label = str(b.get("label") or "").strip()[:200] or "Untitled memo"
        recips = [str(r).strip()[:200] for r in (b.get("recipients") or []) if str(r).strip()]
        if len(recips) > 50:
            raise ValueError("50 recipients max per memo")
        if not recips:
            recips = ["(no recipient)"]
        links = []
        for item in (b.get("links") or [])[:20]:
            url = str(item.get("url") or "").strip()
            fallback = str(item.get("fallback_url") or "").strip() or None
            if not core.safe_url(url):
                raise ValueError("Not a web link: %s" % url[:80])
            if fallback and not core.safe_url(fallback):
                raise ValueError("Fallback must be a web link")
            links.append({"url": url, "fallback_url": fallback,
                          "expires_at": _num(item.get("expires_at")),
                          "max_clicks": _int(item.get("max_clicks"))})
        trackers = core.create_memo(srv.db, label, recips, links, _num(b.get("nudge_after_h")),
                                    secret=srv.cfg["relay_secret"], base_url=base)
        for t in trackers:
            t["html"] = core.render_html(base, t)
            t["text"] = core.render_text(base, t)
        return self._json(201, {"trackers": trackers})
