# open_E

> **Status: under development.** open_E works in Local mode and the test suite passes, but it is not production-ready yet. Tunnel mode has not been tested end to end against a live Cloudflare tunnel, and Relay mode (a permanent address) is planned for v1.1. Expect rough edges and breaking changes. See [TODO.md](TODO.md).

Free, local-first email tracking with a straight face. Find out who opened your email and clicked your links, without paying for a tracker or handing your data to one.

A small Python server plus a Chrome, Edge or Brave extension. No accounts, no sign-up, no cost. Your data stays in `~/.open_e`.

## Quick start

1. **Start the server.** Python 3.9+, nothing to install.
   ```bash
   cd server && python3 -m open_e      # Windows: py -m open_e
   ```
2. **Load the extension.** Open `chrome://extensions`, turn on *Developer mode*, choose *Load unpacked*, and pick the `extension/` folder. Click the toolbar icon. It pairs with the server by itself.
3. **File a memo.** In the popup, fill in *Re:*, *To:* and any links, click **File memo**, then **Copy** next to each recipient. Paste into the email body. One copy per recipient, so each person gets their own pixel.
4. **Watch.** You get a notification when someone opens the email or clicks a link. **Ledger ↗** has the full history.

## Pick a mode

Switch any time in the extension: **Ledger → Settings → Reachability**. A mode only decides where *new* memos point. Emails you already sent keep their original address.

| | **Local** (default) | **Tunnel** | **Relay** (v1.1) |
|---|---|---|---|
| Cost | Free | Free | Free |
| Account | None | None | Free Cloudflare account |
| Reaches real recipients | No, this computer only | Yes | Yes |
| Address | `127.0.0.1` | Random `*.trycloudflare.com`, new on every start | Permanent `*.workers.dev` |
| Earlier emails after a restart | n/a | Stop tracking | Keep working |
| Computer must be on | Yes | Yes | No |
| Third party | None | Cloudflare (transport only) | Cloudflare (transport and brief storage) |

**Local** is for trying it out. **Tunnel** is for real use: install [`cloudflared`](https://github.com/cloudflare/cloudflared/releases) once (`brew install cloudflared`, or `winget install Cloudflare.cloudflared`), pick *Tunnel* in Settings, and the app does the rest. Keep the computer on while you wait for replies, and expect earlier emails to stop tracking after a restart.

Running your own tunnel or port forward? Set a custom address under *Advanced* in Settings (Local mode).

## What it does

- Open and click tracking, per recipient
- **Real or Robot?** Apple Mail Privacy Protection, security scanners and link checkers are recognised and never counted as opens
- **Forward detector:** flags memos a second person is reading
- **Self-destructing links:** after N clicks, after N days, or when you revoke them
- **Follow-up nudges** for memos nobody opened
- **The Dundies:** a weekly leaderboard of your most engaged recipients
- **Attention meter** (Local mode; experimental elsewhere): glanced, read or studied
- Quiet hours, CSV export, and a shield so your own views never count

## Honest limits

- Gmail loads images through Google's proxy, so you'll see "Opened via proxy" without device or location, and repeat opens may be hidden by caching.
- Apple Mail Privacy Protection preloads every image. Those show as robots, so real Apple Mail opens can be invisible.
- Recipients who block images can only be tracked through link clicks.
- Quick tunnels are documented by Cloudflare as testing and development only: no uptime guarantee, 200 in-flight requests, and the address changes on every restart ([docs](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/do-more-with-tunnels/trycloudflare/)).
- To test on one machine, paste the pixel URL into a browser tab or view the email in another browser profile. The shield deliberately blocks your own profile from loading it as an image.

## Privacy

- Everything is stored on your computer. IP addresses are kept only as salted hashes.
- The extension talks to `127.0.0.1` and nothing else. There is no analytics and no telemetry.
- In Tunnel mode, recipients' pixel and link requests pass through Cloudflare on their way to you. The admin API is never reachable through the tunnel.
- Tracking people without telling them is restricted in some places (for example under the GDPR and ePrivacy rules). Check what applies to you and your recipients, and disclose where required.

## Develop

```bash
cd server && python3 -m unittest discover -s tests -t . -v
python3 tools/make_icons.py extension/icons
```

## Roadmap

**v1.1, Relay mode:** a tiny Cloudflare Worker with a free D1 database keeps a permanent address alive while your computer is off and hands the hits to your computer when it's back. It fits the free tier at roughly 25,000 opens a day ([Workers](https://developers.cloudflare.com/workers/platform/pricing/), [D1](https://developers.cloudflare.com/d1/platform/pricing/)). The setup guide will be a click-through in the Cloudflare dashboard, with no Node required.

## License

MIT. See [LICENSE](LICENSE).
