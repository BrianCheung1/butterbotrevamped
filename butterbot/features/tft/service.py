"""TFT lookups: a player's newest games (each downloaded once, then saved), their
rank, and the name map."""

import asyncio
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

from butterbot.core.clock import to_db_time, utcnow
from butterbot.core.cooldown import Cooldown
from butterbot.core.logger import setup_logger
from butterbot.features.tft import rules
from butterbot.features.tft.api import (
    DEFAULT_REGION,
    LATER,
    NOW,
    ApiUnavailable,
    KeyExpired,
    PlayerNotFound,
    RateLimited,
    RiotClient,
    TftError,
)
from butterbot.features.tft.repository import TftRepository

logger = setup_logger("Tft")

MATCHES_LOOKED_AT = 30  # newest games read per lookup (each new one costs a request)
REFRESH_EVERY = 120  # seconds between Refresh lookups of one player, whoever asks
PROJECT = Path(__file__).resolve().parents[3]


class NoGames(TftError):
    """Nothing to show; the message is shown to the user."""


@dataclass
class TftReport:
    name: str
    tag: str
    region: str
    puuid: str
    queue: str
    games: list[dict]  # saved games in the queue, newest first
    totals: rules.Totals
    rank: rules.Rank | None
    names: dict[str, str] = field(repr=False)
    missing: int = 0  # games that couldn't be downloaded (API busy)
    rank_known: bool = True  # False: Riot didn't answer, so the rank is unknown

    def me(self, game: dict) -> dict | None:
        return rules.player_in(game, self.puuid)


@dataclass
class RankRefresh:
    updated: int = 0
    kept: int = 0  # Riot didn't answer; the saved rank stays
    stopped: bool = False  # rate limited: the rest wait for the next run


class TftService:
    def __init__(self, api: RiotClient, repo: TftRepository) -> None:
        self.api = api
        self.repo = repo
        self._names: dict[str, str] | None = None
        self.refreshes = Cooldown(REFRESH_EVERY)  # keyed by TftStatsScreen.key
        # One download per player at a time: two lookups of the same player
        # share the games instead of both spending Riot's limit on them.
        self._locks: dict[str, asyncio.Lock] = {}

    async def names(self) -> dict[str, str]:
        if self._names is None:
            self._names = await self.repo.names()
        return self._names

    async def refresh_names(self) -> int:
        """Download Community Dragon's data and keep its name map. Returns how
        many names there are."""
        data = await self.api.static_data()
        names = await _build_names(data)
        if names and names != await self.names():
            await self.repo.replace_names(names)
            self._names = names
        return len(names)

    async def stats(
        self, name: str, tag: str, region: str | None, queue: str
    ) -> TftReport:
        """No region: the one the player was saved with, or NA."""
        account = await self.api.account(name, tag, region or DEFAULT_REGION)
        puuid = account["puuid"]
        region = region or await self.repo.region_of(puuid) or DEFAULT_REGION
        ids = await self.api.match_ids(puuid, region, MATCHES_LOOKED_AT)
        shown = (account.get("gameName") or name, account.get("tagLine") or tag)
        who = f"**{shown[0]}#{shown[1]}**"
        if not ids:
            raise NoGames(
                f"{who} has no TFT games in {region.upper()}. If they play in another "
                "region, pick it with the `region` option."
            )
        async with self._locks.setdefault(puuid, asyncio.Lock()):
            saved = await self.repo.games(ids)
            new, missing = await self._download(
                [i for i in ids if i not in saved], region
            )
        saved.update({g["id"]: g for g in new})
        games = [g for i in ids if (g := saved.get(i)) and rules.in_queue(g, queue)]
        totals = rules.totals(games, puuid)
        if not totals.games:
            raise NoGames(
                f"{who} has no {rules.queue_label(queue)} games in their last "
                f"{MATCHES_LOOKED_AT}. Try another `queue`, or All queues."
            )
        rank, rank_known = await self._rank(puuid, region)
        saved_region = await self.repo.region_of(puuid)
        if rank is None and saved_region not in (None, region):
            # Matches only need the cluster, so a wrong region from the same one
            # still finds games; its league answer is empty. Keep what's saved.
            region, rank_known = saved_region, False
        await self.repo.save_player(
            *shown,
            region,
            puuid,
            rank.label if rank else None,
            rank.lp if rank else None,
            update_rank=rank_known,
        )
        return TftReport(
            name=shown[0],
            tag=shown[1],
            region=region,
            puuid=puuid,
            queue=queue,
            games=games,
            totals=totals,
            rank=rank,
            names=await self.names(),
            missing=missing,
            rank_known=rank_known,
        )

    async def _download(self, ids: list[str], region: str) -> tuple[list[dict], int]:
        """Download and save new games, newest first. Stops when the API is busy:
        returns (games saved, how many are still missing)."""
        games = []
        for i, match_id in enumerate(ids):
            try:
                raw = await self.api.match(match_id, region, NOW)
            except (RateLimited, ApiUnavailable) as e:
                logger.info(f"[TFT] stopped downloading games: {type(e).__name__}")
                await self.repo.save_games(games)
                return games, len(ids) - i
            except PlayerNotFound:
                continue  # Riot doesn't have this game any more
            if game := rules.compact_game(raw):
                games.append(game)
        await self.repo.save_games(games)
        return games, 0

    async def find_account(
        self, name: str, tag: str, region: str | None = None
    ) -> tuple[str, str, str, str]:
        """A Riot ID's account, for /link: (name and tag as Riot writes them,
        region, puuid), saved to the leaderboard. Raises PlayerNotFound."""
        account = await self.api.account(name, tag, region or DEFAULT_REGION)
        puuid = account["puuid"]
        region = region or await self.repo.region_of(puuid) or DEFAULT_REGION
        shown = (account.get("gameName") or name, account.get("tagLine") or tag)
        rank, known = await self._rank(puuid, region)
        await self.repo.save_player(
            *shown,
            region,
            puuid,
            rank.label if rank else None,
            rank.lp if rank else None,
            update_rank=known,
        )
        return shown[0], shown[1], region, puuid

    async def renamed(self, puuid: str) -> tuple[str, str] | None:
        """The account's Riot ID now, or None if Riot can't say."""
        try:
            account = await self.api.account_by_puuid(puuid)
        except TftError:
            return None
        if account.get("gameName") and account.get("tagLine"):
            return account["gameName"], account["tagLine"]
        return None

    async def _rank(self, puuid: str, region: str) -> tuple[rules.Rank | None, bool]:
        """(The ranked entry or None if unranked, whether Riot answered)."""
        try:
            return rules.parse_rank(await self.api.league(puuid, region)), True
        except PlayerNotFound:
            return None, True
        except (RateLimited, ApiUnavailable):
            return None, False  # the games still show; the rank is left out

    async def leaderboard(self) -> list[dict]:
        return rules.board(await self.repo.players())

    async def refresh_ranks(self) -> RankRefresh:
        """Ask Riot for every saved player's rank, in the background (it leaves
        room for people's commands). Stops at a rate limit or an expired key."""
        result, ranks, started = RankRefresh(), [], to_db_time(utcnow())
        for p in await self.repo.players():
            try:
                entries = await self.api.league(p["puuid"], p["region"], LATER)
            except PlayerNotFound:
                entries = []
            except (RateLimited, KeyExpired):  # the rest would fail the same way
                result.stopped = True
                break
            except ApiUnavailable as e:
                logger.warning(f"[TFT] kept {p['name']}#{p['tag']}'s rank: {e}")
                result.kept += 1
                continue
            rank = rules.parse_rank(entries)
            ranks.append(
                (p["key"], rank.label if rank else None, rank.lp if rank else None)
            )
        await self.repo.save_ranks(ranks, started)
        result.updated = len(ranks)
        return result

    async def saved_game(self, match_id: str) -> dict | None:
        return (await self.repo.games([match_id])).get(match_id)


async def _build_names(data: bytes) -> dict[str, str]:
    """Run names.py in its own process: parsing the 24 MB file takes about 100 MB,
    which goes back to the system when that process ends."""
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "butterbot.features.tft.names",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=PROJECT,
    )
    out, err = await process.communicate(data)
    if process.returncode != 0:
        logger.error(
            f"Building TFT names failed: {err.decode(errors='replace')[-500:]}"
        )
        return {}
    return json.loads(out)
