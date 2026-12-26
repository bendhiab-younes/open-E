import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from open_e import gif
from open_e.server import OfficeServer

ORIGIN = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"

# A stand-in for cloudflared that prints a tunnel URL and then idles.
FAKE_READY = (
    "import sys, time\n"
    "sys.stderr.write('INF |  https://fake-owl.trycloudflare.com  |\\n')\n"
    "sys.stderr.flush()\n"
    "time.sleep(60)\n"
)
FAKE_SILENT = "import time\ntime.sleep(60)\n"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


OPENER = urllib.request.build_opener(_NoRedirect)


class ServerBase(unittest.TestCase):
    stream_seconds = 0
    fake_cf = None

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        cf = None
        if self.fake_cf:
            script = Path(self.tmp.name) / "fake_cloudflared.py"
            script.write_text(self.fake_cf)
            cf = [sys.executable, str(script)]
        self.srv = OfficeServer(("127.0.0.1", 0), self.tmp.name,
                                stream_seconds=self.stream_seconds, cloudflared=cf)
        self.base = "http://127.0.0.1:%d" % self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05},
                         daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.srv.db.close()
        self.tmp.cleanup()

    def req(self, path, method="GET", body=None, key=None, origin=ORIGIN,
            ua="TestAgent/1.0", headers=None):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.base + path, data=data, method=method)
        r.add_header("User-Agent", ua)
        if origin:
            r.add_header("Origin", origin)
        if key:
            r.add_header("X-Open-E-Key", key)
        if data is not None:
            r.add_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            r.add_header(k, v)
        try:
            with OPENER.open(r) as resp:
                return resp.status, resp.headers, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    def pair(self):
        code, _, body = self.req("/api/pair")
        self.assertEqual(code, 200)
        return json.loads(body)["secret"]

    def create(self, key, **extra):
        body = {"label": "Q3", "recipients": ["jim@x.test"],
                "links": [{"url": "https://example.com"}]}
        body.update(extra)
        code, _, raw = self.req("/api/trackers", "POST", body, key)
        self.assertEqual(code, 201, raw)
        t = json.loads(raw)["trackers"][0]
        # Age the tracker so hits aren't treated as instant robot prefetches.
        self.srv.db.w("UPDATE trackers SET created_at = created_at - 600 WHERE id=?", (t["id"],))
        return t

    def mode(self, key):
        return json.loads(self.req("/api/mode", key=key)[2])

    def switch(self, key, mode):
        code, _, raw = self.req("/api/mode", "POST", {"mode": mode}, key)
        return code, json.loads(raw)

    def wait_ready(self, key):
        for _ in range(100):
            m = self.mode(key)
            if m["state"] == "ready":
                return m
            time.sleep(0.05)
        self.fail("tunnel never became ready")


class AuthTest(ServerBase):
    def test_health_is_public(self):
        code, _, body = self.req("/api/health", origin=None)
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["ok"])

    def test_pair_rejects_web_origins_and_locks_after_first_use(self):
        self.assertEqual(self.req("/api/pair", origin="https://evil.test")[0], 403)
        self.pair()
        self.assertEqual(self.req("/api/pair")[0], 403)

    def test_pair_works_without_an_origin_header_like_chrome_extensions(self):
        # Real Chrome omits Origin on an extension's plain GET (found in the browser run).
        code, _, body = self.req("/api/pair", origin=None, headers={"Sec-Fetch-Site": "none"})
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["secret"])

    def test_pair_refuses_cross_site_requests_even_without_origin(self):
        code, _, _ = self.req("/api/pair", origin=None, headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(code, 403)

    def test_api_requires_key(self):
        self.assertEqual(self.req("/api/trackers")[0], 401)
        self.assertEqual(self.req("/api/trackers", key="wrong")[0], 401)

    def test_cors_only_for_extension_origin(self):
        _, h, _ = self.req("/api/health", "OPTIONS")
        self.assertEqual(h.get("Access-Control-Allow-Origin"), ORIGIN)
        _, h, _ = self.req("/api/health", "OPTIONS", origin="https://evil.test")
        self.assertIsNone(h.get("Access-Control-Allow-Origin"))


class GuardTest(ServerBase):
    def test_admin_api_refuses_a_non_local_host_header(self):
        code, _, _ = self.req("/api/health", origin=None,
                              headers={"Host": "abc-def.trycloudflare.com"})
        self.assertEqual(code, 403)

    def test_pairing_is_guarded_too_and_stays_available_afterwards(self):
        code, _, _ = self.req("/api/pair", headers={"Host": "abc-def.trycloudflare.com"})
        self.assertEqual(code, 403)
        self.pair()  # still unpaired, so the real extension can pair

    def test_admin_api_refuses_requests_carrying_cloudflare_headers(self):
        key = self.pair()
        code, _, _ = self.req("/api/trackers", key=key, headers={"CF-Connecting-IP": "9.9.9.9"})
        self.assertEqual(code, 403)

    def test_public_routes_still_work_through_a_tunnel_host(self):
        key = self.pair()
        t = self.create(key)
        code, _, body = self.req("/p/%s.gif" % t["id"], origin=None,
                                 headers={"Host": "x.trycloudflare.com", "CF-Connecting-IP": "9.9.9.9"})
        self.assertEqual((code, body), (200, gif.PIXEL))

    def test_cf_connecting_ip_gives_each_reader_their_own_hash(self):
        key = self.pair()
        t = self.create(key)
        for ip in ("9.9.9.9", "8.8.8.8"):
            self.req("/p/%s.gif" % t["id"], origin=None, headers={"CF-Connecting-IP": ip})
        hashes = {r["ip_hash"] for r in self.srv.db.q("SELECT ip_hash FROM events")}
        self.assertEqual(len(hashes), 2)

    def test_forged_or_unsigned_ids_are_ignored(self):
        key = self.pair()
        t = self.create(key)
        forged = t["id"][:12] + ("AAAAAA" if t["id"][12:] != "AAAAAA" else "BBBBBB")
        self.assertEqual(self.req("/p/%s.gif" % forged, origin=None)[2], gif.PIXEL)
        self.assertEqual(self.req("/l/%s" % forged, origin=None)[0], 404)
        self.assertEqual(self.srv.db.q1("SELECT COUNT(*) n FROM events")["n"], 0)


class FlowTest(ServerBase):
    def test_create_open_click_and_detail(self):
        key = self.pair()
        t = self.create(key)
        self.assertIn("/p/%s.gif" % t["id"], t["html"])
        self.assertIn("/l/%s" % t["links"][0]["id"], t["text"])

        code, h, body = self.req("/p/%s.gif" % t["id"], origin=None)
        self.assertEqual((code, h["Content-Type"], body), (200, "image/gif", gif.PIXEL))
        self.assertIn("no-store", h["Cache-Control"])
        # Push the open into the past so the click isn't seen as a link scanner.
        self.srv.db.w("UPDATE events SET ts = ts - 60")

        code, h, _ = self.req("/l/%s" % t["links"][0]["id"], origin=None)
        self.assertEqual((code, h["Location"]), (302, "https://example.com"))

        _, _, raw = self.req("/api/trackers/%s" % t["id"], key=key)
        d = json.loads(raw)
        self.assertEqual((d["opens"], d["clicks"]), (1, 1))
        self.assertFalse(d["stale"])

    def test_unknown_pixel_is_still_a_gif(self):
        code, h, body = self.req("/p/nope.gif", origin=None)
        self.assertEqual((code, body), (200, gif.PIXEL))

    def test_unknown_link_is_404_page(self):
        code, h, body = self.req("/l/nope", origin=None)
        self.assertEqual(code, 404)
        self.assertIn(b"Nothing filed under that", body)

    def test_revoked_link_shows_gone_page(self):
        key = self.pair()
        t = self.create(key)
        lid = t["links"][0]["id"]
        self.assertEqual(self.req("/api/links/%s/revoke" % lid, "POST", {}, key)[0], 200)
        code, _, body = self.req("/l/%s" % lid, origin=None)
        self.assertEqual(code, 410)
        self.assertIn(b"left the building", body)

    def test_rejects_unsafe_urls(self):
        key = self.pair()
        code, _, _ = self.req("/api/trackers", "POST",
                              {"recipients": ["a"], "links": [{"url": "javascript:alert(1)"}]}, key)
        self.assertEqual(code, 400)

    def test_events_cursor_and_shield_key(self):
        key = self.pair()
        t = self.create(key)
        _, _, raw = self.req("/api/events", key=key)
        first = json.loads(raw)
        self.assertEqual(first["events"], [])
        self.assertIn("127.0.0.1", first["shield_key"])
        self.req("/p/%s.gif" % t["id"], origin=None)
        _, _, raw = self.req("/api/events?after=%d" % first["cursor"], key=key)
        later = json.loads(raw)
        self.assertEqual(len(later["events"]), 1)
        self.assertGreater(later["cursor"], first["cursor"])

    def test_settings_override_base_url_in_local_mode(self):
        key = self.pair()
        code, _, raw = self.req("/api/settings", "POST",
                                {"public_base_url": "https://abc.example.org/"}, key)
        self.assertEqual(json.loads(raw)["public_base_url"], "https://abc.example.org")
        t = self.create(key)
        self.assertIn("https://abc.example.org/p/", t["html"])
        self.assertEqual(self.req("/api/settings", "POST", {"public_base_url": "file:///x"}, key)[0], 400)

    def test_export_csv(self):
        key = self.pair()
        code, h, body = self.req("/api/export.csv", key=key)
        self.assertEqual(code, 200)
        self.assertTrue(body.startswith(b"ts,label"))

    def test_awards_endpoint(self):
        key = self.pair()
        code, _, raw = self.req("/api/awards", key=key)
        self.assertEqual((code, json.loads(raw)["leaderboard"]), (200, []))


class StreamTest(ServerBase):
    stream_seconds = 0.3

    def test_human_open_streams_padded_gif_and_records_dwell(self):
        key = self.pair()
        t = self.create(key)
        code, _, body = self.req("/p/%s.gif" % t["id"], origin=None)
        self.assertEqual(body, gif.PADDED)
        # The server writes dwell_ms right after the last byte; give it a moment.
        dwell = None
        for _ in range(20):
            _, _, raw = self.req("/api/trackers/%s" % t["id"], key=key)
            dwell = json.loads(raw)["events"][0]["dwell_ms"]
            if dwell is not None:
                break
            time.sleep(0.05)
        self.assertGreaterEqual(dwell, 250)


class ModeTest(ServerBase):
    fake_cf = FAKE_READY

    def test_default_is_local(self):
        key = self.pair()
        m = self.mode(key)
        self.assertEqual((m["mode"], m["state"]), ("local", "ready"))
        self.assertTrue(m["base_url"].startswith("http://127.0.0.1:"))
        self.assertIsNone(m["custom_base_url"])

    def test_switching_to_tunnel_changes_where_new_memos_point(self):
        key = self.pair()
        local_memo = self.create(key)
        self.assertEqual(self.switch(key, "tunnel")[0], 200)
        m = self.wait_ready(key)
        self.assertEqual(m["base_url"], "https://fake-owl.trycloudflare.com")
        memo = self.create(key)
        self.assertIn("https://fake-owl.trycloudflare.com/p/", memo["html"])
        self.assertIn("http://127.0.0.1", local_memo["html"])
        self.assertIn("https://fake-owl.trycloudflare.com", m["shield_bases"])
        self.assertTrue(any(b.startswith("http://127.0.0.1") for b in m["shield_bases"]))

    def test_mode_persists_in_config(self):
        key = self.pair()
        self.switch(key, "tunnel")
        self.assertEqual(self.srv.cfg["mode"], "tunnel")
        self.assertIn('"mode": "tunnel"', (Path(self.tmp.name) / "config.json").read_text())

    def test_memos_from_a_dead_tunnel_are_flagged(self):
        key = self.pair()
        self.switch(key, "tunnel")
        self.wait_ready(key)
        t = self.create(key)
        self.switch(key, "local")
        _, _, raw = self.req("/api/trackers/%s" % t["id"], key=key)
        self.assertTrue(json.loads(raw)["stale"])

    def test_unknown_and_unreleased_modes_are_rejected(self):
        key = self.pair()
        self.assertEqual(self.switch(key, "banana")[0], 400)
        code, body = self.switch(key, "relay")
        self.assertEqual(code, 400)
        self.assertIn("v1.1", body["error"])

    def test_base_url_override_only_in_local_mode(self):
        key = self.pair()
        self.switch(key, "tunnel")
        code, _, _ = self.req("/api/settings", "POST", {"public_base_url": "https://x.example.org"}, key)
        self.assertEqual(code, 400)


class SlowTunnelTest(ServerBase):
    fake_cf = FAKE_SILENT

    def test_memo_creation_waits_for_the_tunnel(self):
        key = self.pair()
        self.switch(key, "tunnel")
        code, _, raw = self.req("/api/trackers", "POST", {"label": "x", "recipients": ["a"]}, key)
        self.assertEqual(code, 409)
        self.assertIn("starting", json.loads(raw)["error"])


class MissingCloudflaredTest(ServerBase):
    def test_reports_the_install_command(self):
        key = self.pair()
        with mock.patch("open_e.tunnel.find_binary", return_value=None):
            code, body = self.switch(key, "tunnel")
        self.assertEqual(code, 200)
        self.assertEqual(body["state"], "error")
        self.assertIn("not found", body["detail"])
        self.assertTrue(body["install_cmd"])

    def test_memo_creation_says_why_instead_of_asking_to_wait(self):
        key = self.pair()
        with mock.patch("open_e.tunnel.find_binary", return_value=None):
            self.switch(key, "tunnel")
        code, _, raw = self.req("/api/trackers", "POST", {"label": "x", "recipients": ["a"]}, key)
        self.assertEqual(code, 409)
        error = json.loads(raw)["error"]
        self.assertIn("cloudflared not found", error)
        self.assertNotIn("starting", error)


class MeterModeTest(ServerBase):
    stream_seconds = 0.3
    fake_cf = FAKE_READY

    def test_attention_meter_is_off_in_tunnel_mode(self):
        key = self.pair()
        t = self.create(key)
        self.switch(key, "tunnel")
        self.wait_ready(key)
        code, _, body = self.req("/p/%s.gif" % t["id"], origin=None)
        self.assertEqual(body, gif.PIXEL)
