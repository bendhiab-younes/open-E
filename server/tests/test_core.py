import tempfile
import unittest
from pathlib import Path

from open_e import core
from open_e.db import DB

CFG = {"secret": "s3cret"}
APPLE = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko)"
IPHONE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
          "AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148")
T0 = 1_000_000.0


class CoreBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = DB(Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def memo(self, recipients=("jim@example.com",), links=(), nudge=None):
        return core.create_memo(self.db, "Q3 pricing", list(recipients), list(links), nudge, now=T0)

    def hit(self, tid, kind="open", ip="1.1.1.1", ua=APPLE, dt=600, link_id=None):
        tracker = core.get_tracker(self.db, tid)
        return core.record_event(self.db, CFG, tracker, kind, ip, ua, link_id=link_id, now=T0 + dt)


class MemoTest(CoreBase):
    def test_one_tracker_per_recipient(self):
        out = self.memo(recipients=["jim@x.test", "pam@x.test"])
        self.assertEqual([t["recipient"] for t in out], ["jim@x.test", "pam@x.test"])
        self.assertNotEqual(out[0]["id"], out[1]["id"])

    def test_render_html_has_pixel_and_tracked_link(self):
        [t] = self.memo(links=[{"url": "https://example.com/a?b=1&c=2"}])
        html = core.render_html("http://h:1/", t)
        self.assertIn('src="http://h:1/p/%s.gif"' % t["id"], html)
        self.assertIn('href="http://h:1/l/%s"' % t["links"][0]["id"], html)
        self.assertIn("https://example.com/a?b=1&amp;c=2", html)
        self.assertEqual(core.render_text("http://h:1", t), "http://h:1/l/%s" % t["links"][0]["id"])

    def test_safe_url(self):
        self.assertTrue(core.safe_url("https://example.com/x"))
        self.assertTrue(core.safe_url("http://127.0.0.1:8765"))
        self.assertFalse(core.safe_url("javascript:alert(1)"))
        self.assertFalse(core.safe_url("https://"))
        self.assertFalse(core.safe_url("ftp://example.com"))


class EventTest(CoreBase):
    def test_human_opens_get_ordinals(self):
        [t] = self.memo()
        self.assertEqual(self.hit(t["id"], dt=600)["ordinal"], 1)
        self.assertEqual(self.hit(t["id"], dt=700)["ordinal"], 2)

    def test_robot_open_has_no_ordinal_and_does_not_count(self):
        [t] = self.memo()
        ev = self.hit(t["id"], ua="Mozilla/5.0")
        self.assertEqual(ev["verdict"], "prefetch")
        self.assertIsNone(ev["ordinal"])
        stats = core.tracker_detail(self.db, t["id"])
        self.assertEqual((stats["opens"], stats["robots"]), (0, 1))

    def test_second_reader_flags_forward(self):
        [t] = self.memo()
        self.hit(t["id"], ip="1.1.1.1", ua=APPLE, dt=600)
        self.hit(t["id"], ip="2.2.2.2", ua=IPHONE, dt=900)
        d = core.tracker_detail(self.db, t["id"])
        self.assertTrue(d["forwarded"])
        self.assertEqual(d["readers"], 2)

    def test_same_reader_twice_is_not_forward(self):
        [t] = self.memo()
        self.hit(t["id"], dt=600)
        self.hit(t["id"], dt=900)
        d = core.tracker_detail(self.db, t["id"])
        self.assertFalse(d["forwarded"])
        self.assertEqual(d["opens"], 2)

    def test_dwell_sets_best_bucket(self):
        [t] = self.memo()
        ev = self.hit(t["id"])
        core.set_dwell(self.db, ev["id"], 20000)
        self.assertEqual(core.tracker_detail(self.db, t["id"])["best_dwell"], "studied")

    def test_list_trackers_newest_first_and_hides_archived(self):
        a = self.memo(recipients=["a"])[0]
        b = core.create_memo(self.db, "later", ["b"], [], None, now=T0 + 10)[0]
        self.assertEqual([t["id"] for t in core.list_trackers(self.db)], [b["id"], a["id"]])
        core.archive(self.db, b["id"])
        self.assertEqual([t["id"] for t in core.list_trackers(self.db)], [a["id"]])


class IdTest(unittest.TestCase):
    def test_signed_ids_validate(self):
        ident = core.new_id("k")
        self.assertEqual(len(ident), 18)
        self.assertTrue(core.valid_id("k", ident))
        self.assertFalse(core.valid_id("other", ident))
        flipped = ident[:-1] + ("A" if ident[-1] != "A" else "B")
        self.assertFalse(core.valid_id("k", flipped))
        self.assertFalse(core.valid_id("k", "short"))
        self.assertFalse(core.valid_id("k", None))

    def test_unsigned_ids_are_still_18_chars_but_do_not_validate(self):
        ident = core.new_id()
        self.assertEqual(len(ident), 18)
        self.assertFalse(core.valid_id("k", ident))

    def test_signature_matches_shared_vector(self):
        # The v1.1 relay Worker must produce the same signature in JavaScript.
        self.assertEqual(core.sign("k", "abcdefghijkl"), "Al_tLU")


class StaleTest(CoreBase):
    def memo_at(self, base):
        return core.create_memo(self.db, "m", ["x"], [], None, now=T0, base_url=base)[0]

    def test_dead_tunnel_memos_are_flagged(self):
        new = "https://new-one.trycloudflare.com"
        old = self.memo_at("https://old-one.trycloudflare.com")
        cur = self.memo_at(new)
        loc = self.memo_at("http://127.0.0.1:8765")
        stale = {r["id"]: r["stale"] for r in core.list_trackers(self.db, current_base=new)}
        self.assertEqual(stale, {old["id"]: True, cur["id"]: False, loc["id"]: False})
        self.assertTrue(core.tracker_detail(self.db, old["id"], current_base=new)["stale"])

    def test_known_bases_lists_every_url_in_use_plus_current(self):
        self.memo_at("https://old-one.trycloudflare.com")
        self.memo_at("http://127.0.0.1:8765")
        bases = core.known_bases(self.db, "https://live.trycloudflare.com")
        self.assertEqual(set(bases), {"https://old-one.trycloudflare.com",
                                      "http://127.0.0.1:8765",
                                      "https://live.trycloudflare.com"})


class LinkTest(CoreBase):
    def test_max_clicks_then_fallback(self):
        [t] = self.memo(links=[{"url": "https://x.test", "max_clicks": 1,
                                "fallback_url": "https://fb.test"}])
        link = core.get_link(self.db, t["links"][0]["id"])
        self.assertEqual(core.link_target(self.db, link, now=T0 + 600), (True, "https://x.test"))
        self.hit(t["id"], kind="click", link_id=link["id"], dt=600)
        self.assertEqual(core.link_target(self.db, link, now=T0 + 700), (False, "https://fb.test"))

    def test_robot_clicks_do_not_burn_max_clicks(self):
        [t] = self.memo(links=[{"url": "https://x.test", "max_clicks": 1}])
        link = core.get_link(self.db, t["links"][0]["id"])
        self.hit(t["id"], kind="click", link_id=link["id"], ua="Mozilla/5.0 Mimecast", dt=600)
        self.assertTrue(core.link_target(self.db, link, now=T0 + 700)[0])

    def test_expiry_without_fallback(self):
        [t] = self.memo(links=[{"url": "https://y.test", "expires_at": T0 + 100}])
        link = core.get_link(self.db, t["links"][0]["id"])
        self.assertEqual(core.link_target(self.db, link, now=T0 + 50), (True, "https://y.test"))
        self.assertEqual(core.link_target(self.db, link, now=T0 + 200), (False, None))

    def test_revoke(self):
        [t] = self.memo(links=[{"url": "https://z.test"}])
        core.revoke_link(self.db, t["links"][0]["id"])
        link = core.get_link(self.db, t["links"][0]["id"])
        self.assertEqual(core.link_target(self.db, link, now=T0 + 10), (False, None))


class NudgeTest(CoreBase):
    def test_nudge_fires_once_when_overdue_and_unopened(self):
        [t] = self.memo(nudge=1)
        self.assertEqual(core.due_nudges(self.db, now=T0 + 1800), [])
        due = core.due_nudges(self.db, now=T0 + 3700)
        self.assertEqual([n["id"] for n in due], [t["id"]])
        self.assertEqual(core.due_nudges(self.db, now=T0 + 9999), [])

    def test_opened_tracker_is_not_nudged(self):
        [t] = self.memo(nudge=1)
        self.hit(t["id"], dt=600)
        self.assertEqual(core.due_nudges(self.db, now=T0 + 3700), [])


class CursorTest(CoreBase):
    def test_events_between_returns_only_counted_new_events(self):
        [t] = self.memo()
        start = core.cursor(self.db)
        self.hit(t["id"], ua="Mozilla/5.0", dt=600)   # robot, hidden
        self.hit(t["id"], dt=700)                      # human
        end = core.cursor(self.db)
        evs = core.events_between(self.db, start, end)
        self.assertEqual([e["verdict"] for e in evs], ["human"])
        self.assertEqual(evs[0]["recipient"], "jim@example.com")
        self.assertEqual(evs[0]["label"], "Q3 pricing")


class AwardsTest(CoreBase):
    def test_scores_and_titles(self):
        jim, pam = self.memo(recipients=["jim", "pam"], links=[{"url": "https://x.test"}])
        for dt in (600, 700, 800):
            ev = self.hit(jim["id"], dt=dt)
        core.set_dwell(self.db, ev["id"], 20000)          # studied: +2
        self.hit(pam["id"], dt=600)
        self.hit(pam["id"], kind="click", link_id=pam["links"][0]["id"], dt=900)
        res = core.awards(self.db, now=T0 + 1000)
        board = {b["recipient"]: b["score"] for b in res["leaderboard"]}
        self.assertEqual(board, {"jim": 11, "pam": 8})
        titles = {a["title"]: a["recipient"] for a in res["awards"]}
        self.assertEqual(titles, {"The Hot Lead": "jim", "Most Likely to Reply": "pam",
                                  "Best Lurker": "jim"})

    def test_old_events_excluded(self):
        [t] = self.memo()
        self.hit(t["id"], dt=600)
        self.assertEqual(core.awards(self.db, now=T0 + 8 * 86400)["leaderboard"], [])


class ExportTest(CoreBase):
    def test_csv_has_header_and_rows(self):
        [t] = self.memo()
        self.hit(t["id"], dt=600)
        lines = core.export_csv(self.db).strip().splitlines()
        self.assertTrue(lines[0].startswith("ts,label,recipient,kind"))
        self.assertEqual(len(lines), 2)
