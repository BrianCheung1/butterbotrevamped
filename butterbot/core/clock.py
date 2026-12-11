"""UTC time, and the text format SQLite's CURRENT_TIMESTAMP uses."""

from datetime import UTC, datetime

DB_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


def utcnow() -> datetime:
    return datetime.now(UTC)


def to_db_time(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime(DB_TIME_FORMAT)


def from_db_time(text: str | None) -> datetime | None:
    if text is None:
        return None
    return datetime.strptime(text, DB_TIME_FORMAT).replace(tzinfo=UTC)


def parse_stored_time(text: str) -> datetime:
    """A stored time in the DB format or the ISO text older rows used (UTC)."""
    moment = datetime.fromisoformat(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)
