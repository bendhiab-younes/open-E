# What's left

## Before the first public push
- [ ] Replace "open_E contributors" in `LICENSE` with your name.
- [ ] Live-test Tunnel mode on a network that allows Cloudflare quick tunnels
      (`brew install cloudflared`, start with `python3 -m open_e --mode tunnel`). Check:
      the tunnel URL appears, a new memo's pixel and links work through the public address,
      and `/api/*` is refused through the tunnel host.
- [ ] Decide what to do with `plans/` and `specs/` (kept as design history; they mention the tools
      used to build the project in a few places).

## v1.1
- [ ] Relay mode (Cloudflare Worker + D1, permanent URL): Worker, relay sync in the server, deploy guide
      (dashboard click-through, with wrangler as an alternative).

## Polish
- [ ] Visible focus ring on text inputs (today only the bottom border changes colour).
- [ ] Run the impeccable `critique` and `polish` passes (only the code-level `audit` was run; no P0/P1 found).
- [ ] Test on Linux and Windows (autostart and paths are unit-tested only).
