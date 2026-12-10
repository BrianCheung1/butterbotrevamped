"""Every finished game in a log, plus each player's records: streaks, biggest
win and loss, total wagered. Covers roll, slots, blackjack and heists.

record() runs inside the settle transaction, so the money and the record
always agree. The log keeps LOG_DAYS of games for sessions and the trend;
records are kept as running totals, so they outlive the log.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from butterbot.core.clock import from_db_time, to_db_time, utcnow

LOG_DAYS = 30
SESSION_GAP = timedelta(minutes=30)  # a break this long starts a new session
MIN_STREAK_RECORD = 3  # a best streak shorter than this isn't announced
TREND_DAYS = 7


@dataclass
class Progress:
    """What one game did to the player's run: shown on the result embed."""

    streak: int = 0  # +3: three wins in a row; -2: two losses in a row
    session_net: int = 0
    session_games: int = 0
    new_records: list[str] = field(default_factory=list)  # see RECORD_NAMES


RECORD_NAMES = {
    "biggest_win": "biggest win",
    "biggest_loss": "biggest loss",
    "best_win_streak": "longest win streak",
}


def next_streak(streak: int, net: int) -> int:
    """A tie leaves the streak alone; a win or loss extends or restarts it."""
    if net > 0:
        return streak + 1 if streak > 0 else 1
    if net < 0:
        return streak - 1 if streak < 0 else -1
    return streak


def update(rec: dict, net: int) -> tuple[dict, list[str]]:
    """The record row's new values after a game, and the records it broke.

    A record only counts as broken when it beats an earlier one, so a first
    win isn't announced as a "new biggest win".
    """
    streak = next_streak(rec.get("streak", 0), net)
    new = {
        "streak": streak,
        "best_win_streak": max(rec.get("best_win_streak", 0), streak),
        "worst_loss_streak": max(rec.get("worst_loss_streak", 0), -streak),
    }
    broken = []
    if net > rec.get("biggest_win", 0):
        if rec.get("biggest_win", 0) > 0:
            broken.append("biggest_win")
        new["biggest_win"] = net
    if -net > rec.get("biggest_loss", 0):
        if rec.get("biggest_loss", 0) > 0:
            broken.append("biggest_loss")
        new["biggest_loss"] = -net
    best_before = rec.get("best_win_streak", 0)
    if streak > best_before and streak >= MIN_STREAK_RECORD and best_before > 0:
        broken.append("best_win_streak")
    return new, broken


def session(games: list[tuple[datetime, int]], now: datetime) -> tuple[int, int]:
    """(net, games) of the current session. `games` is (played_at, net), newest
    first; the session runs back to the first gap of SESSION_GAP or more."""
    net = count = 0
    later = now
    for played_at, game_net in games:
        if later - played_at >= SESSION_GAP:
            break
        net, count, later = net + game_net, count + 1, played_at
    return net, count


def daily_nets(
    games: list[tuple[datetime, int]], now: datetime, days: int = TREND_DAYS
) -> list[int]:
    """Net per UTC day for the last `days` days, oldest first."""
    today = now.date()
    nets = [0] * days
    for played_at, net in games:
        age = (today - played_at.date()).days
        if 0 <= age < days:
            nets[days - 1 - age] += net
    return nets


class GameRecords:
    """The log and record rows. Takes the connection, so it joins the
    caller's transaction."""

    def __init__(self, db) -> None:
        self.db = db

    @property
    def _conn(self):
        return self.db.connection

    async def get(self, user_id: int) -> dict:
        async with self._conn.execute(
            "SELECT * FROM game_records WHERE user_id = ?", (user_id,)
        ) as cursor:
            row = await cursor.fetchone()
        return dict(row) if row else {}

    async def recent(self, user_id: int, since: datetime) -> list[tuple[datetime, int]]:
        """(played_at, net) of the player's games since `since`, newest first."""
        async with self._conn.execute(
            "SELECT played_at, net FROM game_log WHERE user_id = ? AND played_at >= ? "
            "ORDER BY played_at DESC, id DESC",
            (user_id, to_db_time(since)),
        ) as cursor:
            rows = await cursor.fetchall()
        return [(from_db_time(r[0]), r[1]) for r in rows]

    async def record(
        self,
        user_id: int,
        game: str,
        bet: int,
        net: int,
        now: datetime | None = None,
    ) -> Progress:
        """Log a finished game and update the records. Call inside a transaction."""
        now = now or utcnow()
        stamp = to_db_time(now)
        await self._conn.execute(
            "INSERT INTO game_log (user_id, game, bet, net, played_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (user_id, game, bet, net, stamp),
        )
        await self._conn.execute(
            "DELETE FROM game_log WHERE user_id = ? AND played_at < ?",
            (user_id, to_db_time(now - timedelta(days=LOG_DAYS))),
        )
        await self._conn.execute(
            "INSERT OR IGNORE INTO game_records (user_id, since) VALUES (?, ?)",
            (user_id, stamp),
        )
        rec = await self.get(user_id)
        new, broken = update(rec, net)
        if "biggest_win" in new:
            new |= {"biggest_win_game": game, "biggest_win_at": stamp}
        if "biggest_loss" in new:
            new |= {"biggest_loss_game": game, "biggest_loss_at": stamp}
        new |= {"games": rec["games"] + 1, "wagered": rec["wagered"] + bet}
        sets = ", ".join(f"{k} = ?" for k in new)  # keys are fixed names above
        await self._conn.execute(
            f"UPDATE game_records SET {sets} WHERE user_id = ?",
            (*new.values(), user_id),
        )
        recent = await self.recent(user_id, now - SESSION_GAP * 48)
        session_net, session_games = session(recent, now)
        return Progress(new["streak"], session_net, session_games, broken)
