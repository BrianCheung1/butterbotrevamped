"""Which member changes the mod log reports, with no Discord code."""

from datetime import datetime

MUTED, UNMUTED = "muted", "unmuted"


def timeout_change(
    before: datetime | None, after: datetime | None, now: datetime
) -> str | None:
    """MUTED when a timeout starts or changes length, UNMUTED when one is lifted
    early, None when the timeout didn't change. A timeout that simply runs out
    sends no update, so it isn't reported."""
    if before == after:
        return None
    if after is not None and after > now:
        return MUTED
    if before is not None and before > now:
        return UNMUTED
    return None
