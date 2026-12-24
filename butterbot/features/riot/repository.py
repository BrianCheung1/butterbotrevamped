"""Linked Riot accounts (riot_links), with ranks read from the Valorant and
TFT leaderboards' own tables."""

from butterbot.core.clock import to_db_time, utcnow
from butterbot.core.database import DatabaseManager
from butterbot.features.riot.rules import Link

COLUMNS = (
    "user_id", "name", "tag", "valorant_puuid", "valorant_region", "tft_puuid",
    "tft_region",
)  # fmt: skip
SELECT = (
    "SELECT l.user_id, l.name, l.tag, l.valorant_puuid, l.valorant_region, "
    "l.tft_puuid, l.tft_region, v.rank, v.elo, t.rank, t.lp FROM riot_links l "
    "LEFT JOIN valorant_players v ON v.name = lower(l.name) AND v.tag = lower(l.tag) "
    "LEFT JOIN tft_players t ON t.puuid = l.tft_puuid "
)


def _link(row) -> Link:
    return Link(*row)


class LinkRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @property
    def _conn(self):
        return self.db.connection

    async def get(self, user_id: int) -> Link | None:
        async with self._conn.execute(
            SELECT + "WHERE l.user_id = ?", (user_id,)
        ) as cursor:
            row = await cursor.fetchone()
        return _link(row) if row else None

    async def save(self, link: Link) -> None:
        """Link (or re-link) the user's account; it replaces any old one."""
        values = tuple(getattr(link, c) for c in COLUMNS)
        async with self.db.transaction():
            await self._conn.execute(
                f"INSERT INTO riot_links ({', '.join(COLUMNS)}, linked_at) "
                f"VALUES ({', '.join('?' * len(COLUMNS))}, ?) "
                "ON CONFLICT(user_id) DO UPDATE SET "
                + ", ".join(f"{c} = excluded.{c}" for c in COLUMNS[1:])
                + ", linked_at = excluded.linked_at",
                (*values, to_db_time(utcnow())),
            )

    async def delete(self, user_id: int) -> None:
        async with self.db.transaction():
            await self._conn.execute(
                "DELETE FROM riot_links WHERE user_id = ?", (user_id,)
            )

    async def rename(self, user_id: int, name: str, tag: str) -> None:
        """The account was renamed in Riot: show and look up the new Riot ID."""
        async with self.db.transaction():
            await self._conn.execute(
                "UPDATE riot_links SET name = ?, tag = ? WHERE user_id = ?",
                (name, tag, user_id),
            )
