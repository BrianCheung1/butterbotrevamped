"""/valorant matchup's data: every tracked player's saved games, read in the
background (after the jobs that save games, at startup) and kept, so a click
only looks the lineup up (docs/performance.md)."""

import asyncio
import json

from butterbot.features.valorant.repository import GameRepository, PlayerRepository
from butterbot.features.valorant.rules import matchup
from butterbot.features.valorant.rules.matchup import Played, Report

READ_CHUNK = 100  # saved games read at a time (a few MB of JSON)
FORMAT = 1  # the kept file's shape: a different one is read again


class MatchupService:
    def __init__(self, players: PlayerRepository, games: GameRepository | None) -> None:
        self.players, self.games = players, games
        # match id -> the game from each tracked player's side ([] for none)
        self._read: dict[str, list[tuple[str, Played]]] = {}
        self._tracked: frozenset[str] = frozenset()
        self._version = 0  # goes up whenever _read changes
        self._lock = asyncio.Lock()  # a job and a click read once
        self._kept: tuple[tuple, dict[str, list[Played]]] | None = None
        self.names: dict[str, tuple[str, str]] = {}  # puuid -> (name, tag)

    async def read(self) -> dict[str, list[Played]]:
        """Read the saved games not read yet (all of them the first time, or
        when the tracked players change), then each player's games."""
        async with self._lock:
            rows = await self.players.tracked()
            self.names = {r["puuid"]: (r["name"], r["tag"]) for r in rows}
            tracked = frozenset(self.names)
            if tracked != self._tracked:  # a new player's old games count too
                self._read.clear()
                self._tracked = tracked
                self._version += 1
            if self.games is not None:
                share = {p: p for p in tracked}
                ids = await self.games.game_ids()
                new = sorted(ids - self._read.keys())
                for start in range(0, len(new), READ_CHUNK):
                    chunk = new[start : start + READ_CHUNK]
                    texts = await self.games.game_texts(chunk)
                    self._read.update(
                        await asyncio.to_thread(_read, chunk, texts, share)
                    )
                    self._version += 1
            key = (self._version, tracked)
            if self._kept is None or self._kept[0] != key:
                games = list(self._read.values())
                self._kept = (key, await asyncio.to_thread(matchup.by_player, games))
            return self._kept[1]

    def data(self) -> dict:
        """What's been read, to keep over a restart (JSON): reading every
        saved game again takes a while of the server's CPU."""
        return {
            "format": FORMAT,
            "tracked": sorted(self._tracked),
            "games": {
                mid: [[p, g.started, g.map, g.agent, g.won, list(g.mates)]
                      for p, g in entries]
                for mid, entries in self._read.items()
            },
        }  # fmt: skip

    def load(self, data) -> int:
        """Take back what `data` kept (nothing if it's in another shape or
        broken); returns how many games."""
        try:
            if data["format"] != FORMAT:
                return 0
            tracked = frozenset(data["tracked"])
            share = {p: p for p in tracked}
            games = {
                mid: [
                    (share[p], Played(started, map_name, agent, won,
                                      tuple(share[m] for m in mates)))
                    for p, started, map_name, agent, won, mates in entries
                ]
                for mid, entries in data["games"].items()
            }  # fmt: skip
        except (KeyError, TypeError, ValueError):
            return 0
        self._tracked, self._read = tracked, games
        self._version += 1
        return len(games)

    async def played(self, puuid: str) -> list[Played]:
        return (await self.read()).get(puuid, [])

    async def report(
        self, team: list[str], map_name: str | None, agents: dict[str, str]
    ) -> Report:
        """The lineup's records (a few ms: only its players' games)."""
        return matchup.report(team, await self.read(), map_name, agents)


def _read(ids: list[str], texts: list[str], tracked: dict[str, str]) -> dict:
    """One chunk (in a thread): each game from its tracked players' sides.
    Every id gets an entry, so a game with none of them isn't read again."""
    found = {mid: [] for mid in ids}
    for text in texts:
        game = json.loads(text)
        if game.get("id") in found:
            found[game["id"]] = matchup.played_in(game, tracked)
    return found
