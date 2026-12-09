"""Active shop buffs (XP boost, steal luck, theft resistance)."""

from dataclasses import dataclass
from datetime import UTC, datetime

from butterbot.core.clock import to_db_time, utcnow


@dataclass(frozen=True)
class Buff:
    multiplier: float
    expires_at: datetime


def parse_time(text: str) -> datetime:
    """Read a stored time: the DB format, or the ISO text older rows used."""
    moment = datetime.fromisoformat(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


async def active_buffs(
    conn, user_id: int, now: datetime | None = None
) -> dict[str, Buff]:
    # datetime() reads both the DB format and the ISO text older rows used.
    async with conn.execute(
        "SELECT buff_type, multiplier, expires_at FROM user_buffs "
        "WHERE user_id = ? AND datetime(expires_at) > datetime(?)",
        (user_id, to_db_time(now or utcnow())),
    ) as cursor:
        rows = await cursor.fetchall()
    return {r[0]: Buff(r[1], parse_time(r[2])) for r in rows}


def apply(value: float, buffs: dict[str, Buff], buff_type: str) -> float:
    buff = buffs.get(buff_type)
    return value * buff.multiplier if buff else value
