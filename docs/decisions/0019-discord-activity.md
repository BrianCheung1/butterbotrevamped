# 0019: A Discord Activity, served by the bot through Tailscale Funnel

## Context

The owner wanted games richer than buttons and forms (a word game first), in a mini web app
inside Discord: an Activity. An Activity is a web page Discord loads through its own
proxy (`<app id>.discordsays.com`), so it needs a public HTTPS address to fetch it from.
Signing in with the page also needs a small back end, because trading the sign-in code for
a token uses the app's client secret, which can't go in the page. The Oracle server had
nothing serving the web (no web server, no Tailscale, no Node) and about 550 MB of memory
free.

## Options

Four choices, each with options:

1. **Hosting.** (a) Tailscale Funnel: free, a fixed
   `https://<machine>.<tailnet>.ts.net` address, the certificate handled, no ports opened,
   and the owner already uses Tailscale. (b) Cloudflare Tunnel: needs a domain (about $10
   a year), no ports opened. (c) A domain with Caddy: port 443 open on the server.
2. **Back end.** (a) Inside the bot, a small aiohttp server (aiohttp already comes with
   discord.py): it shares the database and the money ledger, but the page is down during
   a bot restart. (b) A separate service: it stays up through restarts, but it's a second
   writer on the SQLite file, with duplicated code.
3. **Page.** (a) Plain JavaScript with Discord's SDK bundled once into a file kept in the
   repo: no Node on the server and no build on deploy. (b) Vite and npm: needs a build
   wherever it's deployed.
4. **First slice.** (a) A test Activity first (sign in, your money, who's here),
   to prove the hosting and sign-in. (b) The word game straight away.

## Choice

1a, 2a, 3a and 4a (owner, 2027-01-02).

- `butterbot/features/activity/`: the cog serves the page on `127.0.0.1` (port
  `ACTIVITY_PORT`, default 8086) while the bot runs. It's off until
  `DISCORD_CLIENT_SECRET` is set in `.env`. Tailscale Funnel forwards the public address
  to that port (`deploy/README.md`).
- The page's routes answer with and without the `/.proxy` prefix Discord's proxy adds:
  the page, `/api/config` (the client id), `/api/token` (code for token) and `/api/me`
  (your wallet, bank and streak, for a valid token only). It asks only for the `identify`
  scope.
- `static/discord-sdk.js` is `@discord/embedded-app-sdk` bundled by
  `tools/discord_sdk.sh`. Run it again to move to a newer SDK.
- Turning Activities on gives the app a Launch command (type 4) that discord.py doesn't
  know, and Discord refuses a global command sync that leaves it out. So
  `core.command_sync.sync_global` sends it back with the bot's commands.

## Why

Funnel is free and needs no domain or open port. An Activity inside the bot can pay into
wallets through the ledger like every other feature. Plain JavaScript keeps the deploy a
`git pull`. Revisit 1 if Funnel's bandwidth limits or its `ts.net` address get in the way
(Cloudflare Tunnel, with a domain). Revisit 2 if restarts interrupting games become a
problem.
