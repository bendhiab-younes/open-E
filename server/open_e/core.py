"""Domain logic: memos, events, stats, links, nudges, awards, export."""
import base64
import csv
import hashlib
import hmac
import html
import io
import secrets
import time
from urllib.parse import urlparse

from . import classify as C

COUNTED = ("human", "proxy")
_COUNTED_SQL = "('human','proxy')"


def sign(secret, rand):
    """6-char HMAC tag for a 12-char random ID. The relay Worker (v1.1) must match this."""
    mac = hmac.new(secret.encode("utf-8"), rand.encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).decode("ascii").rstrip("=")[:6]


def new_id(secret=None):
    """18 URL-safe chars: 12 random + 6 signature. Unsigned (random tail) if no secret."""
    rand = secrets.token_urlsafe(9)
    return rand + (sign(secret, rand) if secret else secrets.token_urlsafe(4))


def valid_id(secret, ident):
    """True if ident carries a correct signature. Cheap gate against junk and forged hits."""
    return (
        isinstance(ident, str)
        and len(ident) == 18
        and hmac.compare_digest(sign(secret, ident[:12]), ident[12:])
    )


def _h(*parts):
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def ip_hash(secret, ip):
    return _h(secret, ip)[:16]


def fingerprint(iph, client, device):
    return _h(iph, client, device)[:12]


def safe_url(url):
    try:
        p = urlparse(url)
    except ValueError:
        return False
    return p.scheme in ("http", "https") and bool(p.netloc)


# ---- memos -----------------------------------------------------------------

def create_memo(db, label, recipients, links=(), nudge_after_h=None, now=None,
                secret=None, base_url=None):
    """Create one tracker per recipient. links: [{url, fallback_url?, expires_at?, max_clicks?}].

    secret signs the IDs; base_url records where this memo's pixel points, which is
    how we later tell that a quick-tunnel URL has died."""
    now = time.time() if now is None else now
    out = []
    for recipient in recipients:
        tid = new_id(secret)
        db.w(
            "INSERT INTO trackers(id,label,recipient,created_at,nudge_after_h,base_url) "
            "VALUES(?,?,?,?,?,?)",
            (tid, label, recipient, now, nudge_after_h, base_url),
        )
        tlinks = []
        for link in links:
            lid = new_id(secret)
            db.w(
                "INSERT INTO links(id,tracker_id,url,fallback_url,expires_at,max_clicks) "
                "VALUES(?,?,?,?,?,?)",
                (lid, tid, link["url"], link.get("fallback_url"),
                 link.get("expires_at"), link.get("max_clicks")),
            )
            tlinks.append({"id": lid, "url": link["url"]})
        out.append({"id": tid, "recipient": recipient, "links": tlinks})
    return out


def render_html(base, tracker):
    base = base.rstrip("/")
    parts = [
        '<p><a href="%s/l/%s">%s</a></p>' % (base, l["id"], html.escape(l["url"]))
        for l in tracker["links"]
    ]
    parts.append(
        '<img src="%s/p/%s.gif" width="1" height="1" alt="" '
        'style="display:block;border:0;width:1px;height:1px">' % (base, tracker["id"])
    )
    return "".join(parts)


def render_text(base, tracker):
    base = base.rstrip("/")
    return "\n".join("%s/l/%s" % (base, l["id"]) for l in tracker["links"])


def get_tracker(db, tid):
    return db.q1("SELECT * FROM trackers WHERE id=?", (tid,))


def get_link(db, lid):
    return db.q1("SELECT * FROM links WHERE id=?", (lid,))


def archive(db, tid):
    db.w("UPDATE trackers SET archived=1 WHERE id=?", (tid,))


# ---- events ----------------------------------------------------------------

def record_event(db, cfg, tracker, kind, ip, ua, link_id=None, now=None):
    """Classify and store an open/click. Returns {id, verdict, ordinal}."""
    now = time.time() if now is None else now
    ua = (ua or "")[:300]
    tid = tracker["id"]
    iph = ip_hash(cfg["secret"], ip)
    client, device = C.parse_ua(ua)
    recent = db.q1(
        "SELECT COUNT(*) n FROM events WHERE tracker_id=? AND ts>=?", (tid, now - 1.0)
    )["n"]
    last_ts = db.q1("SELECT MAX(ts) t FROM events WHERE tracker_id=?", (tid,))["t"]
    verdict, conf = C.classify(ua, client, now, tracker["created_at"], recent, kind, last_ts)
    ordinal = None
    if kind == "open" and verdict in COUNTED:
        ordinal = db.q1(
            "SELECT COUNT(*) n FROM events WHERE tracker_id=? AND kind='open' AND verdict IN "
            + _COUNTED_SQL, (tid,)
        )["n"] + 1
    eid = db.w(
        "INSERT INTO events(tracker_id,link_id,kind,ts,ip_hash,ua,client,device,verdict,"
        "confidence,fingerprint,ordinal) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
        (tid, link_id, kind, now, iph, ua, client, device, verdict, conf,
         fingerprint(iph, client, device), ordinal),
    )
    return {"id": eid, "verdict": verdict, "ordinal": ordinal}


def set_dwell(db, event_id, ms):
    db.w("UPDATE events SET dwell_ms=? WHERE id=?", (int(ms), event_id))


# ---- stats -----------------------------------------------------------------

def _stats(db, tid):
    ev = db.q(
        "SELECT kind, verdict, ip_hash, fingerprint, dwell_ms, ts FROM events WHERE tracker_id=?",
        (tid,),
    )
    opens = [e for e in ev if e["kind"] == "open" and e["verdict"] in COUNTED]
    clicks = [e for e in ev if e["kind"] == "click" and e["verdict"] in COUNTED]
    humans = [e for e in opens if e["verdict"] == "human"]
    readers = len({e["fingerprint"] for e in humans})
    ips = len({e["ip_hash"] for e in humans})
    best = max([e["dwell_ms"] or 0 for e in humans], default=0)
    seen = [e["ts"] for e in opens + clicks]
    return {
        "opens": len(opens),
        "clicks": len(clicks),
        "robots": sum(1 for e in ev if e["verdict"] == "prefetch"),
        "readers": readers,
        "forwarded": readers > 1 and ips > 1,
        "best_dwell": C.dwell_bucket(best),
        "last_seen": max(seen) if seen else None,
    }


def _stale(base_url, current_base):
    """A memo is stale when it points at a quick-tunnel URL that is no longer the live one."""
    if not base_url or base_url == current_base:
        return False
    return (urlparse(base_url).hostname or "").endswith(".trycloudflare.com")


def known_bases(db, current_base=None):
    """Every base URL a memo was sent with (newest first), plus the current one.
    The extension blocks your own browser from loading the pixel at all of them."""
    rows = db.q(
        "SELECT base_url, MAX(created_at) m FROM trackers WHERE base_url IS NOT NULL "
        "GROUP BY base_url ORDER BY m DESC LIMIT 100"
    )
    bases = [r["base_url"] for r in rows]
    if current_base and current_base not in bases:
        bases.insert(0, current_base)
    return bases


def list_trackers(db, limit=50, current_base=None):
    rows = db.q(
        "SELECT * FROM trackers WHERE archived=0 ORDER BY created_at DESC LIMIT ?", (limit,)
    )
    for r in rows:
        r.update(_stats(db, r["id"]))
        r["stale"] = _stale(r["base_url"], current_base)
    return rows


def tracker_detail(db, tid, current_base=None):
    t = get_tracker(db, tid)
    if not t:
        return None
    t.update(_stats(db, tid))
    t["stale"] = _stale(t["base_url"], current_base)
    t["links"] = db.q("SELECT * FROM links WHERE tracker_id=?", (tid,))
    t["events"] = db.q(
        "SELECT id, link_id, kind, ts, client, device, verdict, confidence, dwell_ms, ordinal "
        "FROM events WHERE tracker_id=? ORDER BY ts DESC",
        (tid,),
    )
    return t


# ---- links -----------------------------------------------------------------

def revoke_link(db, lid):
    db.w("UPDATE links SET revoked=1 WHERE id=?", (lid,))


def link_target(db, link, now=None):
    """Return (alive, url). Dead links return their fallback (or None)."""
    now = time.time() if now is None else now
    clicks = db.q1(
        "SELECT COUNT(*) n FROM events WHERE link_id=? AND kind='click' AND verdict IN "
        + _COUNTED_SQL, (link["id"],)
    )["n"]
    dead = (
        bool(link["revoked"])
        or (link["expires_at"] is not None and now >= link["expires_at"])
        or (link["max_clicks"] is not None and clicks >= link["max_clicks"])
    )
    if dead:
        return False, link["fallback_url"]
    return True, link["url"]


# ---- polling ---------------------------------------------------------------

def cursor(db):
    return db.q1("SELECT COALESCE(MAX(id), 0) c FROM events")["c"]


def events_between(db, after, upto):
    return db.q(
        "SELECT e.id, e.tracker_id, e.link_id, e.kind, e.ts, e.client, e.device, e.verdict, "
        "e.ordinal, t.label, t.recipient FROM events e JOIN trackers t ON t.id = e.tracker_id "
        "WHERE e.id > ? AND e.id <= ? AND e.verdict IN " + _COUNTED_SQL + " ORDER BY e.id",
        (after, upto),
    )


def due_nudges(db, now=None):
    """Overdue, never-opened trackers. Marks them nudged so each fires once."""
    now = time.time() if now is None else now
    rows = db.q(
        "SELECT id, label, recipient FROM trackers t WHERE nudge_after_h IS NOT NULL "
        "AND nudged=0 AND archived=0 AND created_at + nudge_after_h * 3600 <= ? "
        "AND NOT EXISTS (SELECT 1 FROM events e WHERE e.tracker_id=t.id AND e.kind='open' "
        "AND e.verdict IN " + _COUNTED_SQL + ")",
        (now,),
    )
    for r in rows:
        db.w("UPDATE trackers SET nudged=1 WHERE id=?", (r["id"],))
    return rows


# ---- Dundies ---------------------------------------------------------------

_DWELL_BONUS = {"read": 1, "studied": 2}


def awards(db, now=None, days=7):
    now = time.time() if now is None else now
    rows = db.q(
        "SELECT t.recipient, e.kind, e.dwell_ms FROM events e JOIN trackers t "
        "ON t.id = e.tracker_id WHERE e.ts >= ? AND e.verdict IN " + _COUNTED_SQL,
        (now - days * 86400,),
    )
    board = {}
    for r in rows:
        b = board.setdefault(r["recipient"],
                             {"recipient": r["recipient"], "opens": 0, "clicks": 0, "score": 0})
        if r["kind"] == "open":
            b["opens"] += 1
            b["score"] += 3 + _DWELL_BONUS.get(C.dwell_bucket(r["dwell_ms"]), 0)
        else:
            b["clicks"] += 1
            b["score"] += 5
    lb = sorted(board.values(), key=lambda b: (-b["score"], b["recipient"]))
    titles = []
    if lb:
        titles.append({"title": "The Hot Lead", "recipient": lb[0]["recipient"]})
    clickers = [b for b in lb if b["clicks"]]
    if clickers:
        top = max(clickers, key=lambda b: b["clicks"])
        titles.append({"title": "Most Likely to Reply", "recipient": top["recipient"]})
    lurkers = [b for b in lb if b["clicks"] == 0 and b["opens"] >= 2]
    if lurkers:
        top = max(lurkers, key=lambda b: b["opens"])
        titles.append({"title": "Best Lurker", "recipient": top["recipient"]})
    return {"leaderboard": lb, "awards": titles}


# ---- export ----------------------------------------------------------------

_CSV_COLS = ["ts", "label", "recipient", "kind", "link_url", "client", "device",
             "verdict", "confidence", "dwell_ms"]


def export_csv(db):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(_CSV_COLS)
    rows = db.q(
        "SELECT e.ts, t.label, t.recipient, e.kind, l.url AS link_url, e.client, e.device, "
        "e.verdict, e.confidence, e.dwell_ms FROM events e JOIN trackers t ON t.id = e.tracker_id "
        "LEFT JOIN links l ON l.id = e.link_id ORDER BY e.id"
    )
    for r in rows:
        w.writerow([r[c] for c in _CSV_COLS])
    return buf.getvalue()
