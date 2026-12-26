# open_E: design spec

Date: 2026-12-19
Status: revised 2026-12-26 (three switchable reachability modes, section 2.1). User decisions on 2026-12-26: Local and Tunnel ship first, Relay follows as v1.1, MIT license. The original design was approved on 2026-12-19.

A minimal email tracker. A Chromium MV3 extension acts as the UI, and a Python server (standard library only) runs locally on macOS, Linux and Windows. The theme takes its tone from *The Office*.

## 1. Goals and non-goals

**Goals**
- Track email opens and link clicks at zero cost. The default mode involves no third party. The two Cloudflare modes are opt-in, free, and labeled as such in the UI.
- Work in any webmail or desktop client: the user pastes rich HTML that we generate.
- Keep idle cost near zero: no server dependencies, no extension framework, no persistent connections.
- Offer pro features, including some that other trackers lack (section 4).
- Look distinctive and avoid a generic AI look (section 6).

**Non-goals (v1)**
- Anything paid. Every mode must work on free tiers. A permanent custom domain (Cloudflare named tunnel) is out of scope because it needs a purchased domain.
- Bundling `cloudflared` or `wrangler`. The user installs them; we detect them and print the install command.
- DOM integration with Gmail or Outlook compose windows.
- Firefox or Safari builds.
- Accounts, teams and sync.
- IP geolocation, which would need an external database or API.

## 2. Architecture

```
┌──────────── Chromium ────────────┐        ┌──────── Python (stdlib) ────────┐
│ popup.html   (create + recent)   │  HTTP  │ open_e/                     │
│ dashboard.html (timeline, stats) │◀──────▶│   server.py   ThreadingHTTPServer│
│ sw.js (alarms poll → notify)     │  JSON  │   api.py      /api/* handlers    │
└──────────────────────────────────┘        │   track.py    /p/ pixel, /l/ link│
            ▲ paste HTML                     │   classify.py human/proxy/bot   │
            │                                │   db.py       sqlite3 (WAL)     │
   any mail client ──GET /p/<tok>.gif──────▶ │   config.py   ~/.open_e/   │
                   ──GET /l/<tok>──────────▶ └──────────────────────────────────┘
```

- Server: `127.0.0.1:8765` by default (`OPEN_E_PORT` overrides it). It binds to loopback in every mode; tunnels and the relay reach it from the outside, never directly. It uses `http.server.ThreadingHTTPServer` with daemon threads.
- Data directory: `~/.open_e/` holds `open_e.db`, `config.json` (secret, public base URL, settings) and `server.log`. On Windows, `Path.home()` resolves this automatically.
- Python 3.9+ standard library only. Nothing to `pip install`.
- Extension: Manifest V3, plain ES modules, no build step.

## 2.1 Reachability modes

A recipient's mail client must be able to fetch the pixel, so the only real question is *where the pixel URL points*. The user picks one of three modes in Settings or with `--mode`, and can switch at any time.

| | **Local** | **Tunnel** (Cloudflare quick tunnel) | **Relay** (Cloudflare Worker, v1.1) |
|---|---|---|---|
| Cost / account | Free / none | Free / none | Free / free Cloudflare account, no domain |
| Reaches real recipients | No, this computer only | Yes | Yes |
| Public URL | `http://127.0.0.1:<port>` | `https://<random>.trycloudflare.com`, new on every start | Permanent `https://<name>.<account>.workers.dev` |
| Old emails after a restart | n/a | Break | Keep working |
| Computer must be on | Yes | Yes | No. Hits are stored at the relay until the next sync. |
| Where data lives | This machine only | This machine, passing through Cloudflare | Briefly in Cloudflare D1, then pulled here and deleted |
| Attention meter | Yes | Off by default (see below) | No |
| Third party involved | None | Cloudflare (transport) | Cloudflare (transport and temporary storage) |

**Release plan (decided 2026-12-26).** v1 ships Local and Tunnel with the mode switch. Relay is v1.1 and gets its own plan. v1 already includes signed IDs, `trackers.base_url`, the reserved `relay_secret` and `relay_url`, and a disabled "Relay" option in Settings, so v1.1 adds the Worker and the sync loop without reworking anything. The `events.src` column and the sync routes in this section are v1.1 work. Deploying the Worker will be documented as a click-through in the Cloudflare dashboard, with `wrangler` as the alternative.

**Free-tier facts** (from Cloudflare's docs, checked 2026-12-26; the README links them and says to re-check):
- Quick tunnels are documented as testing/development only: no uptime guarantee, at most 200 in-flight requests per tunnel, no Server-Sent Events.
- Workers Free: 100,000 requests per day.
- D1 Free: 100,000 rows written, 5 million rows read and 5 GB per day or in total. Indexes count as extra rows written. Per the D1 changelog, queries fail once the limits are exceeded (enforced from 2026-09-01).
- Each relayed open costs about 4 row writes (insert, one index entry, and the delete after sync with its index entry), so the budget is roughly 25,000 events per day. This is far above solo use. When the limit is hit, the Worker still returns the GIF and the redirect where it can, and stops logging.

**Mode state** lives in `config.json` (`mode`, `relay_url`) and drives `base_url`:
- Local: `http://127.0.0.1:<port>`, or `public_base_url` if the user set an override (a DIY port forward or their own tunnel).
- Tunnel: the URL parsed from `cloudflared`'s output. While the tunnel is starting, memo creation returns 409 "Tunnel is still starting".
- Relay: `relay_url`.

**Mode decides where *new* memos point. It does not decide what keeps running.**
- Relay sync runs whenever a `relay_url` is configured, in any mode. Emails sent in Relay mode keep hitting the Worker long after the user switches to Local or Tunnel, and their opens must still be pulled in.
- Each tracker stores the `base_url` it was created with. That column is used to:
  - push only relay trackers' link definitions on a re-sync (never links that point at `127.0.0.1`);
  - build the self-open shield from **every** base URL in use (the distinct `trackers.base_url` values plus the current one), so your own browser never counts opens on older memos either;
  - mark memos whose quick-tunnel URL is no longer the active one as "Sent via a tunnel that no longer exists. Opens after the restart were not recorded." That label is the honest way to show Tunnel mode's main weakness.

**Switching** (`POST /api/mode`) stops the old mode's tunnel subprocess, starts the new mode's, updates `base_url` for new memos, and tells the extension to refresh its shield rules. Already-sent emails keep their original URL. Switching never rewrites them. Switching away from Relay does one final pull and leaves relay sync running.

**Tunnel mode.** `tunnel.py` finds `cloudflared` with `shutil.which`, runs `cloudflared tunnel --url http://127.0.0.1:<port> --no-autoupdate`, reads its stderr for `https://[a-z0-9-]+\.trycloudflare\.com`, and publishes the URL as the base URL. It restarts the process with backoff if it exits. If `cloudflared` is missing, the status reads "cloudflared not found" and shows the install command for the OS (`brew install cloudflared`, `winget install Cloudflare.cloudflared`, or the Linux package page).

**Relay mode.**
- `relay/worker.js` is a Cloudflare Worker (about 120 lines, no dependencies) with a D1 database. `relay/schema.sql` creates two tables: `links(id, url, fallback_url, expires_at, max_clicks, revoked, clicks)` and `events(id, tracker_id, link_id, kind, ts, ip_hash, ua)`.
- Public routes: `GET /p/<id>.gif` records an open and returns the GIF. `GET /l/<id>` looks the link up, applies expiry, max clicks and revocation, records a click, and redirects.
- Sync routes need `Authorization: Bearer <relay_secret>`, compared in constant time: `POST /sync/links` (upsert link definitions, including revocations), `GET /sync/events?after=<n>&limit=500`, and `POST /sync/ack {upto}` (deletes events up to that id).
- The local server runs `relay.py`, which every 30 s pulls events, runs them through the same `classify` and `record_event` path with the original timestamp, and then acks. Duplicates are prevented by a unique `events.src` of the form `relay:<id>`, so a crash between processing and ack is harmless. Creating a memo or revoking a link pushes the link definitions first. If the relay is unreachable the request fails with 502 and nothing is created.
- **Abuse control.** Tracker and link IDs are signed: `id = rand12 + sig6`, where `sig6 = base64url(HMAC-SHA256(relay_secret, rand12))[:6]`. The Worker rejects unsigned IDs without writing anything, so strangers can't fill the database. Signing is used in all modes, so IDs stay valid when the user switches. The Worker also stops accepting events once 50,000 are pending.
- **`relay_secret`** is generated on first run, separate from the API key, and lives in `config.json` and as a Worker secret. The API key never leaves the machine.
- **Limits, stated plainly.** There is no attention meter in this mode. The relay counts clicks toward `max_clicks` using a light robot check (empty or bare `Mozilla/5.0` UA, known scanner UAs), so it is less precise than the local verdict. Revocation takes effect only after the next push from this computer.
- **Deploy.** `python3 -m open_e relay init` prints the exact commands: `npm i -g wrangler`, `wrangler login` (this is where the user connects their free account), `wrangler d1 create open_e`, `wrangler d1 execute open_e --remote --file relay/schema.sql`, `wrangler secret put RELAY_SECRET`, and `wrangler deploy`. It then asks for the resulting `workers.dev` URL and stores it. The user's Cloudflare credentials are handled by `wrangler` and never seen by open_E.

**Client IP.** Through a tunnel, the TCP peer is always `127.0.0.1`. On `/p/` and `/l/`, the server therefore uses the `CF-Connecting-IP` header, but only when the TCP peer is loopback (so a remote client can't forge it). Without this, every open would share one `ip_hash` and the forward detector could never fire. In Relay mode the Worker computes `ip_hash = hex(HMAC-SHA256(relay_secret, ip))[:16]` itself, so raw IPs are never stored in D1. `record_event` accepts either a raw IP or a precomputed hash. Hashes made by the Worker and by the local server use different keys, which is fine because the forward detector only compares hashes within one tracker, and a tracker lives in exactly one mode.

**Admin API protection in tunnel mode.** Tunnel and relay traffic reaches the server from `127.0.0.1`, so a loopback check alone is not enough. `/api/*` (including pairing) is refused unless the `Host` header is `127.0.0.1`, `localhost` or `[::1]` (with an optional port) and no header starts with `cf-`. The API key and extension-origin checks still apply on top.

## 3. Data model (SQLite, WAL)

```sql
trackers(id TEXT PK, label TEXT, recipient TEXT, created_at INT,
         nudge_after_h INT NULL, nudged INT DEFAULT 0, archived INT DEFAULT 0)
links(id TEXT PK, tracker_id TEXT FK, url TEXT, fallback_url TEXT NULL,
      expires_at INT NULL, max_clicks INT NULL, revoked INT DEFAULT 0)
events(id INTEGER PK, tracker_id TEXT, link_id TEXT NULL, kind TEXT,  -- 'open'|'click'
       ts INT, ip_hash TEXT, ua TEXT, client TEXT, device TEXT,
       verdict TEXT,           -- 'human'|'proxy'|'prefetch'
       confidence REAL, dwell_ms INT NULL, fingerprint TEXT,
       ordinal INT NULL,       -- nth counted open of this tracker
       src TEXT UNIQUE NULL)   -- 'relay:<id>' for events pulled from the relay; prevents duplicates
```

- IDs are 18 URL-safe characters: 12 random plus a 6-character HMAC signature (see section 2.1). They are generated in every mode.
- Each recipient gets its own tracker. A single "memo" with three recipients creates three trackers that share a `label`, which allows per-recipient tracking.
- `ip_hash = sha256(secret + ip)[:16]`. Raw IPs are never stored.
- `ts` and `created_at` are REAL Unix seconds, which allows sub-second burst detection.
- "Counted" opens and clicks are those with the verdict `human` or `proxy`. A proxy open (Gmail/Yahoo image proxy) is a real person behind a proxy, so it counts, but it carries no IP or device information.

## 4. Features

### Standard pro features
| Feature | Behavior |
|---|---|
| Open tracking | `GET /p/<tracker>.gif` logs an `open` and returns a 1×1 transparent GIF with `Cache-Control: no-store`. |
| Click tracking | `GET /l/<link>` logs a `click` and responds `302` to the target. |
| Per-recipient | One tracker per recipient (see section 3). |
| Real-time notifications | The service worker polls `/api/events?after=<cursor>` every 30 s with `chrome.alarms` and sends a `chrome.notifications` alert for each new counted event. The toolbar badge shows the unread count. |
| History | The dashboard shows a timeline for each tracker. |
| Client/device detection | `classify.py` parses the UA into a client (Gmail, Apple Mail, Outlook, Thunderbird, Yahoo, browser, unknown) and a device (desktop, mobile, unknown). |
| Self-open shield | The extension installs a `declarativeNetRequest` rule that blocks *image* requests from your own browser to `<public base>/p/`. Viewing your sent email in a non-proxied webmail therefore never counts. Opening the pixel URL directly in a tab is a `main_frame` request, so it still counts, which is handy for testing. |
| Follow-up nudge | Each tracker has an optional `nudge_after_h`. `/api/events` returns trackers that are overdue and have no counted open, and marks them `nudged` in the same step. During quiet hours, the service worker passes `nudges=0` so none are consumed. |
| Quiet hours | An extension setting suppresses notifications during the window. Events are still logged. |
| CSV export | `GET /api/export.csv`, one row per event. |

### Differentiators
1. **Real or Robot? verdict.** `classify.py` assigns each event a verdict and a confidence:
   - `prefetch` (robot): security scanners (Barracuda, Mimecast, Proofpoint, bingpreview); an empty or bare `Mozilla/5.0` UA (Apple Mail Privacy Protection); a hit within 2 s of tracker creation; a third hit inside 1 s; or a click within 2 s of any earlier event on the tracker (link scanner).
   - `proxy`: `GoogleImageProxy` or `YahooMailProxy`. This is a real open, but the IP and device are hidden. Confidence 0.8.
   - `human`: everything else. Confidence starts at 0.9 and drops to 0.6 when the client is unknown.
   The UI shows "Opened" for human events, "Opened via proxy" for proxy events, and a muted "Touched by a robot" for prefetch events, which never count.
2. **Attention meter.** The pixel is a valid GIF padded with a 60-byte comment extension. The server sends the first 22 bytes at once and then streams the remaining 85 bytes evenly over `stream_seconds` (30 s by default). A disconnect ends the stream. The server records `dwell_ms` as the time until the disconnect. Buckets: under 3 s is *glanced*, 3–15 s is *read*, and over 15 s is *studied*. This is best-effort, applies only to human verdicts, and the UI labels it "est." Each streaming request occupies a daemon thread, capped at 32 concurrent streams. Past the cap, the server sends the full GIF immediately. The meter is unavailable in Relay mode (the Worker returns the plain GIF). In Tunnel mode it is **off by default**, because the server writes to `cloudflared` rather than to the mail client. If a client abort doesn't propagate, every open would run the full 30 s and read "studied", and each stream would hold one of the tunnel's 200 in-flight slots. It becomes a Settings opt-in (`attention_meter`) only if the end-to-end test shows that aborts propagate and the dwell values are plausible. Otherwise it stays Local-only, which in practice means it's only exercised when testing.
3. **Forward detector.** `fingerprint = sha256(ip_hash + client + device)[:12]`. If a tracker gets a human open whose fingerprint differs from its first human open's, and a different `ip_hash`, the tracker is flagged as "Possibly forwarded" and the number of distinct readers is shown.
4. **Self-destructing links.** A link can carry `expires_at`, `max_clicks` and `revoked`. Once any of these trips, the redirect goes to `fallback_url`, or to a built-in themed page that says "This link has left the building." The ledger has a Self-destruct button for each link.
5. **Dundie Awards.** The dashboard has a weekly leaderboard of recipients ranked by score = 3×counted opens + 5×counted clicks + dwell bonus (+1 read, +2 studied), with award titles such as "Most Likely to Reply," "The Hot Lead" and "Best Lurker" (opens many times but never clicks).

## 5. HTTP API

All `/api/*` routes require the header `X-Open-E-Key: <secret>`, a loopback `Host` header and no `cf-*` headers (section 2.1). CORS allows only `chrome-extension://*` origins. `/p/` and `/l/` are public.

| Method | Path | Body / query | Returns |
|---|---|---|---|
| GET | `/api/health` | none | `{ok, version}` (no key needed) |
| GET | `/api/pair` | none | `{secret}`, only answered while `config.json` has `paired=false`, then locked. Refused when an `Origin` header is present and isn't `chrome-extension://`, or when `Sec-Fetch-Site` marks the request cross-site. Chrome sends no `Origin` on an extension's plain GET, so a missing `Origin` is allowed. |
| POST | `/api/trackers` | `{label, recipients[], links[{url, expires_at?, max_clicks?, fallback_url?}], nudge_after_h?}` | `{trackers:[{id, recipient, html, text, links:[{id,url}]}]}` |
| GET | `/api/trackers` | `?limit=50` | a list with aggregated stats (human opens, clicks, last seen, forwarded flag, best dwell bucket) |
| GET | `/api/trackers/<id>` | none | the tracker, its links and its events |
| POST | `/api/trackers/<id>/archive` | none | `{ok}` |
| POST | `/api/links/<id>/revoke` | none | `{ok}` |
| GET | `/api/events` | `?after=<cursor>&nudges=0\|1` | `{events:[…], nudges:[…], cursor}`. Without `after`, it returns no events, only the current cursor. |
| GET/POST | `/api/settings` | `{public_base_url}` | `{public_base_url}`. The override is honored only in Local mode (http/https only, empty clears it). |
| GET | `/api/mode` | none | `{mode, base_url, state, detail, install_cmd?}` where `state` is `ready`, `starting` or `error` |
| POST | `/api/mode` | `{mode: local\|tunnel\|relay, relay_url?}` | the same object after switching. 400 for an unknown mode, or for Relay without a URL. |
| GET | `/api/awards` | none | the leaderboard |
| GET | `/api/export.csv` | none | CSV |

The generated `html` for each recipient contains the user's links rewritten to `/l/<id>`, followed by `<img src="{base}/p/{id}.gif" width="1" height="1" alt="" style="display:block;border:0">`.

## 6. UI and theme

**Surfaces**
- Popup (360×560): a header, a "New memo" form (Re: label, To: comma-separated recipients, links one per line, plus a collapsible "Nudge & self-destruct" section). After filing, it shows one **Copy** button per recipient, which writes `text/html` plus a `text/plain` fallback through `navigator.clipboard.write`. Below that sit the 8 most recent trackers, each with a status pill.
- Dashboard (full tab): a tracker list on the left and the selected tracker's timeline on the right, plus tabs for Dundies and Settings. Settings has a three-way mode switch with a live status line (for example "Tunnel up at https://…", or "cloudflared not found" with the install command).
- The popup header shows a mode chip. In Local mode it says "Local · tracks this computer only", and links to Settings.

**Visual direction: a Scranton back office, not a fan site**
- Palette: paper `#F6F2E9`, ink `#1E1D1A`, ledger green `#2F5D50` (rules, success), carbon blue `#2B4C7E` (links, info), and a single Dunder red `#B23A2E` for live or alert states. Muted text is `#6B665C`. Dark mode is a warm charcoal `#1B1A17` with ink and paper swapped.
- Type: system grotesk for UI (`ui-sans-serif, system-ui`); data, tokens and timestamps use `ui-monospace, "SF Mono", Menlo, Consolas`. No web fonts, so nothing is fetched.
- Details: 1px ledger rules instead of cards with shadows, tabular numbers, a memo-style header ("MEMO · To: · Re:"), 4px radius at most, and no gradients, glassmorphism or emoji icons.
- Motion: only a 120 ms fade when a new event arrives, disabled under `prefers-reduced-motion`.
- Copy carries the personality. Empty state: "No one's opened it. Not even Toby." Offline: "The server's out to lunch. Run `python3 -m open_e`." Forwarded: "Someone's passing your memo around." Easter egg: a tracker's 69th counted open sends a notification that says "That's what she said."
- No show logos, character images or trademarked artwork.

## 7. Resource budget
- Server idle: under 25 MB RSS and about 0% CPU (it blocks in `select`). Tunnel mode adds the `cloudflared` process, and Relay mode adds one 30 s poll.
- Extension: the service worker sleeps between 30 s alarms, and the popup and dashboard load nothing remote. Total extension payload under 100 KB.

## 8. Error handling
- The pixel route always returns a valid GIF, even for an unknown token or a DB error. Unknown tokens are not logged.
- The link route sends an unknown token to the themed 404 page, and an expired or revoked link to its fallback.
- SQLite writes go through a single lock, which is safe across threads. Each thread uses its own connection.
- When the server is unreachable, the extension shows an offline state with the start command and skips notifications. The next poll resumes from the stored cursor.
- Memo creation fails with 409 while the tunnel is starting and 502 when the relay can't be reached.
- Link, fallback and base URLs must be `http(s)://host…`; anything else (for example `javascript:`) gets 400.
- Invalid JSON gets a 400 response with `{error}`. A missing or invalid key gets 401.

## 9. Running and distribution
- `python3 -m open_e [--mode local|tunnel|relay]`, run from the repo's `server/` directory, starts the server in the saved mode (Local by default) and prints the pairing instructions. `python3 -m open_e relay init` walks through the Worker deploy.
- `python3 -m open_e --install-autostart` writes a launchd plist (macOS), a systemd user unit (Linux), or a `.bat` in the Startup folder (Windows). `--uninstall-autostart` removes it.
- Load the extension unpacked from `extension/`. On first open, the popup calls `/api/pair` to fetch the secret automatically.

## 10. Testing
- `python3 -m unittest discover server/tests` covers classifier verdicts against a table of real UAs, burst and prefetch timing, link expiry, max clicks and revocation, forward detection, award scoring, the API's auth/CORS rules, pixel bytes and headers, and the HTML generation.
- Server tests run a real `ThreadingHTTPServer` on port 0 against a temporary data directory.
- Tunnel mode is tested with a fake `cloudflared` script that prints a URL, then exits when asked. Relay sync is tested against an in-process fake relay that implements the `/sync` contract.
- The Worker is tested with `node --test`, using `node:sqlite` to stand in for D1. A shared test vector checks that the Python and JavaScript ID signatures match. A `wrangler dev` smoke test is optional.
- Mode switching is tested end to end: base URL, shield refresh, and the 409 and 502 error paths.
- The extension is checked manually by loading it unpacked in Chrome, creating a memo, opening the pixel URL in another browser profile, and confirming the notification, timeline entry and dwell bucket. Argent (Chromium CDP) can drive this.
