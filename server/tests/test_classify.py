import unittest

from open_e.classify import classify, dwell_bucket, parse_ua

GMAIL = "Mozilla/5.0 (Windows NT 5.1; rv:11.0) Gecko Firefox/11.0 (via ggpht.com GoogleImageProxy)"
APPLE = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko)"
IPHONE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
          "AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148")
OUTLOOK = "Mozilla/4.0 (compatible; ms-office; MSOffice 16)"
THUNDER = "Mozilla/5.0 (X11; Linux x86_64; rv:115.0) Gecko/20100101 Thunderbird/115.3.1"
CHROME = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
MIMECAST = "Mozilla/5.0 Mimecast URL protect"

T0 = 1_000_000.0


class ParseUATest(unittest.TestCase):
    def test_clients_and_devices(self):
        cases = [
            (GMAIL, ("Gmail", "unknown")),
            (APPLE, ("Apple Mail", "desktop")),
            (IPHONE, ("Apple Mail", "mobile")),
            (OUTLOOK, ("Outlook", "desktop")),
            (THUNDER, ("Thunderbird", "desktop")),
            (CHROME, ("Browser", "desktop")),
            (MIMECAST, ("Scanner", "unknown")),
            ("", ("Unknown", "unknown")),
        ]
        for ua, want in cases:
            with self.subTest(ua=ua):
                self.assertEqual(parse_ua(ua), want)


class VerdictTest(unittest.TestCase):
    def verdict(self, ua, now=T0 + 600, recent=0, kind="open", last_ts=None):
        client, _ = parse_ua(ua)
        return classify(ua, client, now, T0, recent, kind, last_ts)

    def test_desktop_client_is_human(self):
        self.assertEqual(self.verdict(APPLE), ("human", 0.9))

    def test_unknown_client_is_human_with_low_confidence(self):
        self.assertEqual(self.verdict("HomegrownMailer/1.0"), ("human", 0.6))

    def test_gmail_proxy_is_counted_proxy(self):
        self.assertEqual(self.verdict(GMAIL)[0], "proxy")

    def test_scanner_is_robot(self):
        self.assertEqual(self.verdict(MIMECAST)[0], "prefetch")

    def test_link_preview_bots_and_command_line_tools_are_robots(self):
        for ua in ("WhatsApp/2.23.20.0", "Slackbot-LinkExpanding 1.0", "facebookexternalhit/1.1",
                   "Mozilla/5.0 (compatible; Googlebot/2.1)", "curl/8.7.1", "Wget/1.21",
                   "python-requests/2.31", "TelegramBot (like TwitterBot)"):
            self.assertEqual(self.verdict(ua, kind="click")[0], "prefetch", ua)

    def test_bare_mozilla_is_apple_privacy_prefetch(self):
        self.assertEqual(self.verdict("Mozilla/5.0")[0], "prefetch")

    def test_hit_right_after_creation_is_robot(self):
        self.assertEqual(self.verdict(APPLE, now=T0 + 1)[0], "prefetch")

    def test_burst_is_robot(self):
        self.assertEqual(self.verdict(APPLE, recent=2)[0], "prefetch")

    def test_click_right_after_another_event_is_link_scanner(self):
        self.assertEqual(self.verdict(APPLE, kind="click", last_ts=T0 + 599)[0], "prefetch")

    def test_click_later_is_human(self):
        self.assertEqual(self.verdict(APPLE, kind="click", last_ts=T0 + 100)[0], "human")


class DwellTest(unittest.TestCase):
    def test_buckets(self):
        self.assertIsNone(dwell_bucket(None))
        self.assertIsNone(dwell_bucket(0))
        self.assertEqual(dwell_bucket(2999), "glanced")
        self.assertEqual(dwell_bucket(3000), "read")
        self.assertEqual(dwell_bucket(14999), "read")
        self.assertEqual(dwell_bucket(15000), "studied")
