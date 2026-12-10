"""Saved patch notes, drafts waiting for approval, and which PRs are handled."""

from dataclasses import dataclass
from datetime import UTC, datetime

from butterbot.core.database import DatabaseManager


@dataclass(frozen=True)
class Draft:
    id: int
    lines: list[str]
    pr_numbers: list[int]
    status: str


@dataclass(frozen=True)
class Note:
    number: int  # 1 = oldest
    id: int
    author_name: str
    changes: str
    image_url: str | None
    created: datetime


class DraftClosed(Exception):
    """The draft was already posted or skipped."""


def _draft(row) -> Draft:
    return Draft(
        id=row["id"],
        lines=[x for x in row["changes"].split(";") if x],
        pr_numbers=[int(n) for n in row["pr_numbers"].split(",") if n],
        status=row["status"],
    )


class PatchNoteRepository:
    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    @property
    def _conn(self):
        return self.db.connection

    async def _all(self, sql: str, params: tuple = ()):
        async with self._conn.execute(sql, params) as cursor:
            return await cursor.fetchall()

    # ---------------- PRs ----------------

    async def handled(self) -> set[int]:
        return {r[0] for r in await self._all("SELECT pr_number FROM announced_prs")}

    async def record_baseline(self, numbers: list[int]) -> None:
        async with self.db.transaction():
            await self._conn.executemany(
                "INSERT OR IGNORE INTO announced_prs (pr_number, status) "
                "VALUES (?, 'baseline')",
                [(n,) for n in numbers],
            )

    # ---------------- Drafts ----------------

    async def create_draft(self, lines: list[str], pr_numbers: list[int]) -> Draft:
        async with self.db.transaction():
            async with self._conn.execute(
                "INSERT INTO patch_drafts (changes, pr_numbers) VALUES (?, ?) RETURNING id",
                (";".join(lines), ",".join(map(str, pr_numbers))),
            ) as cursor:
                draft_id = (await cursor.fetchone())[0]
            await self._conn.executemany(
                "INSERT OR REPLACE INTO announced_prs (pr_number, status, draft_id) "
                "VALUES (?, 'drafted', ?)",
                [(n, draft_id) for n in pr_numbers],
            )
        return Draft(draft_id, lines, pr_numbers, "pending")

    async def draft(self, draft_id: int) -> Draft | None:
        rows = await self._all("SELECT * FROM patch_drafts WHERE id = ?", (draft_id,))
        return _draft(rows[0]) if rows else None

    async def pending_drafts(self) -> list[Draft]:
        rows = await self._all(
            "SELECT * FROM patch_drafts WHERE status = 'pending' ORDER BY id"
        )
        return [_draft(r) for r in rows]

    async def _open(self, draft_id: int) -> Draft:
        draft = await self.draft(draft_id)
        if draft is None or draft.status != "pending":
            raise DraftClosed()
        return draft

    async def update_draft(self, draft_id: int, lines: list[str]) -> Draft:
        async with self.db.transaction():
            draft = await self._open(draft_id)
            await self._conn.execute(
                "UPDATE patch_drafts SET changes = ? WHERE id = ?",
                (";".join(lines), draft_id),
            )
        return Draft(draft.id, lines, draft.pr_numbers, draft.status)

    async def post_draft(self, draft_id: int, author_id: int, author_name: str) -> Note:
        """Save the draft as the next patch note. Returns it."""
        async with self.db.transaction():
            draft = await self._open(draft_id)
            changes = ";".join(draft.lines)
            async with self._conn.execute(
                "INSERT INTO patch_notes (author_id, author_name, changes) "
                "VALUES (?, ?, ?) RETURNING id",
                (author_id, author_name, changes),
            ) as cursor:
                note_id = (await cursor.fetchone())[0]
            await self._set_status(draft, "posted")
        notes = await self.notes()
        return next(n for n in notes if n.id == note_id)

    async def skip_draft(self, draft_id: int) -> None:
        async with self.db.transaction():
            await self._set_status(await self._open(draft_id), "skipped")

    async def _set_status(self, draft: Draft, status: str) -> None:
        await self._conn.execute(
            "UPDATE patch_drafts SET status = ? WHERE id = ?", (status, draft.id)
        )
        await self._conn.executemany(
            "UPDATE announced_prs SET status = ? WHERE pr_number = ?",
            [(status, n) for n in draft.pr_numbers],
        )

    # ---------------- Saved notes ----------------

    async def notes(self) -> list[Note]:
        """Every saved note, oldest first, numbered from 1."""
        rows = await self._all("SELECT * FROM patch_notes ORDER BY id")
        return [
            Note(
                number=i,
                id=r["id"],
                author_name=r["author_name"],
                changes=r["changes"],
                image_url=r["image_url"],
                created=_parse(r["timestamp"]),
            )
            for i, r in enumerate(rows, start=1)
        ]


def _parse(text: str | None) -> datetime:
    if not text:
        return datetime.now(UTC)
    moment = datetime.fromisoformat(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)
