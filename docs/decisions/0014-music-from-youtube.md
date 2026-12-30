# 0014: Music plays from YouTube through yt-dlp and ffmpeg, inside the bot

## Context

The owner wanted `/play` with a song name or a YouTube or Spotify link, and a player
panel (pause, skip, volume, queue, timer, who queued each song). Discord voice needs
PyNaCl and, since March 2026, Discord's end-to-end encrypted voice (DAVE, the `davey`
package). Spotify can't be streamed at all, and YouTube's terms don't allow streaming
its audio outside its player; the big music bots (Groovy, Rythm) shut down over it in
2021. YouTube also blocks many datacenter servers ("Sign in to confirm you're not a
bot").

## Options

- **A. yt-dlp and ffmpeg inside the bot.** yt-dlp finds the song and its audio link,
  ffmpeg turns it into what Discord voice takes. Three new packages (`yt-dlp`, `PyNaCl`,
  `davey`) and `ffmpeg` on the server. Works only while YouTube lets the server in, and
  yt-dlp needs updating when YouTube changes.
- **B. Lavalink**, the separate Java audio server most big bots use: 300-500 MB of
  memory, which a 1 GB server running the bot can't spare. Same YouTube problems.
- **C. Discord's Watch Together activity:** YouTube's own player in the voice channel.
  Allowed and free to run, but no panel of our own.

## Choice

A, chosen by the owner after a test on the server (2026-12-29): a search from the
Oracle server worked with no cookies or JavaScript runtime, YouTube served Opus audio,
re-encoding took about 5% of one core while playing (1% copying as is), and ffmpeg
peaked at about 60 MB.

## Why

- It's the only option with the panel the owner asked for that fits the server.
- yt-dlp runs in a thread, at most 2 lookups at once, imported only when music is first
  used. A song's audio link expires after a few hours, so it's fetched right before the
  song plays, never when queued.
- Limits keep the load small: 50 songs queued, 10 per person, songs up to 15 minutes,
  and the bot leaves after 3 quiet minutes.

Revisit if YouTube blocks the server for good (then C, or a home-network proxy), or if
several servers playing at once is too much for the CPU.

## Update (2026-12-29): cookies from a spare account

On the first server test YouTube played one song, then refused the next with "Sign in to
confirm you're not a bot". The owner chose cookies from a spare YouTube account over a
proxy through a home connection or Watch Together: `YOUTUBE_COOKIES` in `.env` names a
cookies file kept outside the repo (`*cookies*.txt` is in `.gitignore` too). It goes
further against YouTube's terms, and YouTube can ban that account; if it does, export
cookies from another one.
