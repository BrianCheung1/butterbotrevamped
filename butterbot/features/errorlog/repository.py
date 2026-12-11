"""Which commit the bot last started on, so the next start can list what changed."""

from butterbot.core.database import DatabaseManager


async def last_commit(db: DatabaseManager) -> str | None:
    async with db.connection.execute(
        "SELECT commit_sha FROM bot_version WHERE id = 1"
    ) as cursor:
        row = await cursor.fetchone()
    return None if row is None else row[0]


async def save_commit(db: DatabaseManager, sha: str) -> None:
    async with db.transaction():
        await db.connection.execute(
            "INSERT OR REPLACE INTO bot_version (id, commit_sha) VALUES (1, ?)", (sha,)
        )
