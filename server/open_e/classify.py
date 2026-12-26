"""User-agent parsing and the "Real or Robot?" verdict."""
import re

# (substring, client) checked first; proxies and scanners hide the real device.
_PROXIES = (
    ("googleimageproxy", "Gmail"),
    ("yahoomailproxy", "Yahoo"),
    ("barracuda", "Scanner"),
    ("mimecast", "Scanner"),
    ("proofpoint", "Scanner"),
    ("bingpreview", "Scanner"),
    # link-preview fetchers and command-line tools are never a person reading
    ("whatsapp", "Scanner"),
    ("slackbot", "Scanner"),
    ("facebookexternalhit", "Scanner"),
    ("telegrambot", "Scanner"),
    ("bot", "Scanner"),
    ("spider", "Scanner"),
    ("crawler", "Scanner"),
    ("curl/", "Scanner"),
    ("wget/", "Scanner"),
    ("python-requests", "Scanner"),
)
PROXY_CLIENTS = ("Gmail", "Yahoo")
_BROWSER = re.compile(r"(chrome|firefox|safari|edg)/")
_MOBILE = re.compile(r"iphone|ipad|android|mobile")


def parse_ua(ua):
    """Return (client, device) for a user-agent string."""
    ua = ua or ""
    low = ua.lower()
    for token, client in _PROXIES:
        if token in low:
            return client, "unknown"
    if not ua:
        return "Unknown", "unknown"
    device = "mobile" if _MOBILE.search(low) else "desktop"
    if "thunderbird" in low:
        client = "Thunderbird"
    elif "outlook" in low or "ms-office" in low or "microsoft office" in low:
        client = "Outlook"
    elif "applewebkit" in low and not _BROWSER.search(low) and (
        "macintosh" in low or "iphone" in low or "ipad" in low
    ):
        client = "Apple Mail"
    elif _BROWSER.search(low):
        client = "Browser"
    else:
        client = "Unknown"
    return client, device


def classify(ua, client, now, created_at, recent_count, kind="open", last_ts=None):
    """Return (verdict, confidence).

    verdict is 'human', 'proxy' (real open behind an image proxy) or
    'prefetch' (a robot; never counted).
    recent_count: events on this tracker in the last second.
    last_ts: timestamp of the latest earlier event on this tracker, if any.
    """
    ua = (ua or "").strip()
    if client == "Scanner":
        return "prefetch", 0.95
    if ua in ("", "Mozilla/5.0"):
        return "prefetch", 0.8
    if now - created_at < 2:
        return "prefetch", 0.7
    if recent_count >= 2:
        return "prefetch", 0.75
    if kind == "click" and last_ts is not None and now - last_ts < 2:
        return "prefetch", 0.7
    if client in PROXY_CLIENTS:
        return "proxy", 0.8
    return "human", (0.6 if client == "Unknown" else 0.9)


def dwell_bucket(ms):
    if not ms:
        return None
    if ms < 3000:
        return "glanced"
    if ms < 15000:
        return "read"
    return "studied"
