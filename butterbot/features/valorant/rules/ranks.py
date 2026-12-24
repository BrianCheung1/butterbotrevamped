"""Valorant ranks, times, periods and the rank leaderboard. No Discord or HTTP code."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from butterbot.core.places import placed

DEFAULT_REGION = "na"

# /valorant stats periods: key -> (label, hours back or None). "act" is the
# latest act in the player's matches; "all" is every stored Competitive match.
PERIODS = {
    "session": ("Last 8 hours", 8),
    "day": ("Last 24 hours", 24),
    "week": ("Last 7 days", 24 * 7),
    "month": ("Last 30 days", 24 * 30),
    "act": ("This act", None),
    "all": ("All stored matches", None),
}
DEFAULT_PERIOD = "act"
# /valorant mmr periods: MMR history only reaches back so far.
MMR_PERIODS = {k: PERIODS[k] for k in ("session", "day", "week", "month")}
DEFAULT_MMR_PERIOD = "session"


def period_hours(period: str) -> int | None:
    return PERIODS[period][1]


def period_label(period: str) -> str:
    return PERIODS[period][0]


# Rank icons by competitive tier number (valorant-api.com's public CDN).
TIER_ICON = (
    "https://media.valorant-api.com/competitivetiers/"
    "03621f52-342b-cf4e-4f86-9350a49c6d04/{tier}/smallicon.png"
)


def rank_icon(tier: int | None) -> str | None:
    return TIER_ICON.format(tier=tier) if tier else None


def tracker_link(name: str, tag: str) -> str:
    from urllib.parse import quote

    return (
        "https://tracker.gg/valorant/profile/riot/"
        f"{quote(f'{name}#{tag}', safe='')}/overview"
    )


RANK_ORDER = {
    "radiant": 28,
    "immortal 3": 27, "immortal 2": 26, "immortal 1": 25,
    "ascendant 3": 24, "ascendant 2": 23, "ascendant 1": 22,
    "diamond 3": 21, "diamond 2": 20, "diamond 1": 19,
    "platinum 3": 18, "platinum 2": 17, "platinum 1": 16,
    "gold 3": 15, "gold 2": 14, "gold 1": 13,
    "silver 3": 12, "silver 2": 11, "silver 1": 10,
    "bronze 3": 9, "bronze 2": 8, "bronze 1": 7,
    "iron 3": 6, "iron 2": 5, "iron 1": 4,
    "unrated": 0,
}  # fmt: skip

ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8,
         "IX": 9, "X": 10}  # fmt: skip


# ---------------- Basics ----------------


def parse_time(value: str) -> datetime:
    """An API timestamp ('2026-01-01T12:00:00.000Z') as an aware UTC datetime."""
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def rank_value(rank: str) -> int:
    return RANK_ORDER.get((rank or "").lower(), -1)


def season_key(code: str) -> tuple[int, int]:
    """'e8a3' or 'e9aII' -> (episode, act), for picking the latest. (0, 0) if odd."""
    code = (code or "").lower()
    if not code.startswith("e") or "a" not in code[1:]:
        return (0, 0)
    episode, _, act = code[1:].partition("a")
    try:
        ep = int(episode)
    except ValueError:
        return (0, 0)
    act_num = int(act) if act.isdigit() else ROMAN.get(act.upper(), 0)
    return (ep, act_num)


IMMORTAL = 24  # competitive tier of Immortal 1: from here RR has no 100 cap


def tier_name(tier: int) -> str:
    """Competitive tier number -> 'Gold 3' (RANK_ORDER counts one higher)."""
    for name, value in RANK_ORDER.items():
        if value == tier + 1:
            return name.title()
    return "Unrated"


def elo_tier(elo: int) -> int:
    """The tier an elo falls in: Iron 1 is 0-99, then 100 a tier up to Immortal."""
    return min(max(elo, 0) // 100 + 3, IMMORTAL)


@dataclass(frozen=True)
class Rank:
    name: str
    rr: int
    games_needed: int = 0
    shields: int = 0
    tier: int | None = None  # competitive tier number, for the rank icon
    peak: str | None = None  # "Platinum 1 (V26 Act 2)"
    leaderboard: int | None = None  # Immortal and up: position in the region

    @property
    def to_next(self) -> int | None:
        """RR left to rank up, below Immortal (where RR isn't capped at 100)."""
        unranked = not self.tier or self.tier < 3  # 0 is Unrated, 3 is Iron 1
        if unranked or self.games_needed or self.tier >= IMMORTAL:
            return None
        return max(100 - self.rr, 0)


def parse_rank(mmr: dict) -> Rank:
    """The current rank from a v3 mmr payload ({"data": {"current": ...}})."""
    current = ((mmr or {}).get("data") or {}).get("current") or {}
    if not current:
        raise ValueError("MMR data has no current rank")
    games_needed = current.get("games_needed_for_rating", 0) or 0
    shields = current.get("rank_protection_shields", 0) or 0
    data = mmr["data"]
    extras = {
        "peak": _peak(data.get("peak")),
        "leaderboard": (current.get("leaderboard_placement") or {}).get("rank"),
    }
    if games_needed > 0:
        return Rank("Unrated", 0, games_needed, shields, **extras)
    tier = current.get("tier") or {}
    return Rank(
        tier.get("name", "Unknown"),
        current.get("rr", 0) or 0,
        0,
        shields,
        tier.get("id"),
        **extras,
    )


def _peak(peak: dict | None) -> str | None:
    """'Platinum 1 (V26 Act 2)' from v3 mmr's peak, or None."""
    name = ((peak or {}).get("tier") or {}).get("name")
    if not name:
        return None
    act = act_label((peak.get("season") or {}).get("short"))
    return f"{name} ({act})" if act else name


def account_name(mmr: dict | None) -> tuple[str, str] | None:
    """The player's name and tag as they write it, from a v3 mmr payload."""
    account = ((mmr or {}).get("data") or {}).get("account") or {}
    if account.get("name") and account.get("tag"):
        return account["name"], account["tag"]
    return None


def saved_at(last_updated: str | None) -> datetime | None:
    """When a saved player was last updated. SQLite stores 'YYYY-MM-DD HH:MM:SS' UTC."""
    if not last_updated:
        return None
    try:
        return parse_time(last_updated.replace(" ", "T"))
    except ValueError:
        return None


def is_stale(last_updated: str | None, now: datetime, hours: int = 2) -> bool:
    """Whether a saved player is due a refresh."""
    moment = saved_at(last_updated)
    return moment is None or now - moment >= timedelta(hours=hours)


def sort_leaderboard(players: list[dict]) -> list[dict]:
    """Rated players, best rank then most RR first, each with its "place"
    (the same rank and RR share one)."""
    rated = [p for p in players if (p.get("rank") or "").lower() != "unrated"]
    score = lambda p: (rank_value(p["rank"]), p["elo"])  # noqa: E731
    return placed(sorted(rated, key=score, reverse=True), score)


# From 2025 Riot names seasons by year: the API's episode 10 is V25, 11 is V26.
FIRST_YEAR_EPISODE = 10


def act_label(code: str | None) -> str:
    """'e11a6' -> 'V26 Act 6', 'e9a2' -> 'Episode 9 Act 2'; unknown codes come
    back as they are."""
    if not code:
        return ""
    head, _, act = code.lower().partition("a")
    if head.startswith("e") and head[1:].isdigit() and act.isdigit():
        episode, act = int(head[1:]), int(act)
        if episode >= FIRST_YEAR_EPISODE:
            return f"V{episode - FIRST_YEAR_EPISODE + 25} Act {act}"
        return f"Episode {episode} Act {act}"
    return code
