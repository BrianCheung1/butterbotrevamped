"""Bets and game stats in the database.

A bet's stake leaves the wallet when it's placed and is recorded in open_bets.
Settling pays back stake plus winnings, removes the open bet and updates the
stats, all in one transaction. Open bets left by a restart are refunded.

GameRecords keeps every finished game in a log plus each player's records.
record() runs inside the settle transaction, so the money and the record
always agree. The log keeps LOG_DAYS of games for sessions and the trend;
records are kept as running totals, so they outlive the log.
"""

from datetime import datetime, timedelta

from butterbot.core.clock import from_db_time, to_db_time, utcnow
from butterbot.core.database import DatabaseManager
from butterbot.features.economy.ledger import Reason
from butterbot.features.economy.repository import EconomyRepository
from butterbot.features.gambling.rules import (
    LOG_DAYS,
    SESSION_GAP,
    GameEventType,
    Progress,
    session,
    update,
)

ROLL_HISTORY = 10


class BetAlreadySettled(Exception):
    """The bet was paid out already, e.g. a timeout raced the last click."""


class GamblingRepository:
    def __init__(self, db: DatabaseManager, economy: EconomyRepository) -> None:
        self.db = db
        self.economy = economy
        self.records = GameRecords(db)

    @property
    def _conn(self):
        return self.db.connection

    async def place_bet(self, user_id: int, game: str, amount: int) -> tuple[int, int]:
        """Take the stake. Returns (bet_id, wallet after)."""
        await self.db._create_user_if_not_exists(user_id)
        async with self.db.transaction():
            wallet = await self.economy.debit_wallet(
                user_id, amount, Reason.BET, note=game
            )
            async with self._conn.execute(
                "INSERT INTO open_bets (user_id, game, amount) VALUES (?, ?, ?) RETURNING id",
                (user_id, game, amount),
            ) as cursor:
                bet_id = (await cursor.fetchone())[0]
            await self._conn.execute(
                "INSERT INTO last_bets (user_id, game, amount) VALUES (?, ?, ?) "
                "ON CONFLICT (user_id, game) DO UPDATE SET amount = excluded.amount",
                (user_id, game, amount),
            )
        return bet_id, wallet

    async def last_bet(self, user_id: int, game: str) -> int | None:
        """What the player last bet on `game`, or None if they never have."""
        async with self._conn.execute(
            "SELECT amount FROM last_bets WHERE user_id = ? AND game = ?",
            (user_id, game),
        ) as cursor:
            row = await cursor.fetchone()
        return row[0] if row else None

    async def add_to_bet(self, bet_id: int, user_id: int, amount: int) -> int:
        """Take more stake for an open bet (double down, split). Returns wallet after."""
        async with self.db.transaction():
            async with self._conn.execute(
                "SELECT game FROM open_bets WHERE id = ?", (bet_id,)
            ) as cursor:
                row = await cursor.fetchone()
            wallet = await self.economy.debit_wallet(
                user_id, amount, Reason.BET, note=row[0] if row else None
            )
            await self._conn.execute(
                "UPDATE open_bets SET amount = amount + ? WHERE id = ?",
                (amount, bet_id),
            )
        return wallet

    async def settle(
        self,
        bet_id: int,
        user_id: int,
        payout: int,
        event: GameEventType,
        win: bool | None,
        stat_amount: int,
        roll: tuple[int, int, str, int] | None = None,
    ) -> tuple[int, Progress]:
        """Pay out and record the game. Returns the wallet after, and what the
        game did to the player's streak, session and records.

        `roll` is (player, dealer, result, bet) for the roll history.
        """
        async with self.db.transaction():
            async with self._conn.execute(
                "DELETE FROM open_bets WHERE id = ? RETURNING game, amount", (bet_id,)
            ) as cursor:
                row = await cursor.fetchone()
            if row is None:
                raise BetAlreadySettled(bet_id)
            game, staked = row[0], row[1]
            wallet = await self.economy.credit_wallet(
                user_id, payout, Reason.PAYOUT, note=game
            )
            await self._record(user_id, event, win, stat_amount)
            if roll is not None:
                await self._log_roll(user_id, *roll)
            progress = await self.records.record(user_id, game, staked, payout - staked)
        return wallet, progress

    async def refund_open_bets(self) -> int:
        """Give back every stake that was never settled. Returns how many."""
        async with self.db.transaction():
            async with self._conn.execute(
                "DELETE FROM open_bets RETURNING user_id, amount, game"
            ) as cursor:
                rows = await cursor.fetchall()
            for user_id, amount, game in rows:
                await self.economy.credit_wallet(
                    user_id, amount, Reason.REFUND, note=game
                )
        return len(rows)

    async def _record(
        self, user_id: int, event: GameEventType, win: bool | None, amount: int
    ) -> None:
        """Count the game as played, and won or lost with the amount. A draw
        (win is None) only counts as played. Runs inside settle's transaction."""
        await self.db._create_user_if_not_exists(user_id)
        game = event.value  # a fixed enum value, never user input
        sets = [f"{game}_played = {game}_played + 1"]
        params: list[int] = []
        if win is not None:
            side = "won" if win else "lost"
            sets += [f"{game}_{side} = {game}_{side} + 1",
                     f"{game}_total_{side} = {game}_total_{side} + ?"]  # fmt: skip
            params.append(amount)
        await self._conn.execute(
            f"UPDATE user_game_stats SET {', '.join(sets)} WHERE user_id = ?",
            (*params, user_id),
        )

    async def _log_roll(
        self, user_id: int, player: int, dealer: int, result: str, amount: int
    ) -> None:
        """Keep each player's last ROLL_HISTORY rolls."""
        await self._conn.execute(
            "INSERT INTO roll_history (user_id, user_roll, dealer_roll, result, amount) "
            "VALUES (?, ?, ?, ?, ?)",
            (user_id, player, dealer, result, amount),
        )
        await self._conn.execute(
            "DELETE FROM roll_history WHERE user_id = ? AND id NOT IN ("
            "SELECT id FROM roll_history WHERE user_id = ? "
            "ORDER BY timestamp DESC, id DESC LIMIT ?)",
            (user_id, user_id, ROLL_HISTORY),
        )

    async def stats(self, user_id: int) -> dict:
        await self.db._create_user_if_not_exists(user_id)
        async with self._conn.execute(
            "SELECT * FROM user_game_stats WHERE user_id = ?", (user_id,)
        ) as cursor:
            row = await cursor.fetchone()
        return dict(row) if row else {}

    async def roll_history(self, user_id: int) -> list[dict]:
        async with self._conn.execute(
            "SELECT user_roll, dealer_roll, result, amount, timestamp FROM roll_history "
            "WHERE user_id = ? ORDER BY timestamp DESC, id DESC LIMIT ?",
            (user_id, ROLL_HISTORY),
        ) as cursor:
            return [dict(row) for row in await cursor.fetchall()]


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
