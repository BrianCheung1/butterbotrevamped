"""Titles: cosmetic, one-time purchases shown next to a player's name.

They do nothing but show off, which is the point: something worth buying
once the tools are bought. Bought in /shop, chosen in /equip (Title tab).
"""

from dataclasses import dataclass

PREFIX = "title_"  # shop item keys: title_hustler


@dataclass(frozen=True)
class Title:
    key: str
    name: str
    emoji: str
    price: int

    @property
    def label(self) -> str:
        return f"{self.emoji} {self.name}"

    @property
    def shop_key(self) -> str:
        return PREFIX + self.key


TITLES = {
    t.key: t
    for t in (
        Title("hustler", "Hustler", "🥉", 250_000),
        Title("big_shot", "Big Shot", "🥈", 1_000_000),
        Title("tycoon", "Tycoon", "🥇", 2_500_000),
        Title("mogul", "Mogul", "💎", 10_000_000),
        Title("butter_baron", "Butter Baron", "👑", 50_000_000),
    )
}


def title(key: str | None) -> Title | None:
    return TITLES.get(key) if key else None


def from_shop_key(key: str) -> Title | None:
    return TITLES.get(key.removeprefix(PREFIX)) if key.startswith(PREFIX) else None


def shop_items() -> list[tuple[str, dict]]:
    """Titles as shop items, in price order."""
    return [
        (
            t.shop_key,
            {
                "name": t.label,
                "description": "A title shown next to your name on /balance "
                "and the leaderboards",
                "price": t.price,
            },
        )
        for t in TITLES.values()
    ]
