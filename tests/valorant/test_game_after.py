"""ValorantService.game_after: the game a bet settles on."""

from datetime import UTC, datetime

from butterbot.features.valorant.service import ValorantService


class Api:
    configured = True

    def __init__(self, history: list[tuple[str, int]]) -> None:
        self.rows = history
        self.asked: list[str] = []

    async def history(self, puuid, region, start, priority):
        return {"data": {"History": [
            {"MatchID": m, "GameStartTime": t} for m, t in self.rows
        ], "Total": len(self.rows)}}  # fmt: skip

    async def game(self, match_id, region, priority):
        self.asked.append(match_id)
        return {
            "metadata": {"match_id": match_id, "started_at": "2026-12-30T20:03:00Z"},
            "players": [], "teams": [],
        }  # fmt: skip


def ms(hour: int, minute: int) -> int:
    return int(datetime(2026, 12, 30, hour, minute, tzinfo=UTC).timestamp() * 1000)


async def test_the_first_game_started_since_wins():
    api = Api([("newest", ms(21, 0)), ("next", ms(20, 3)), ("old", ms(19, 0))])
    service = ValorantService(api, repo=None)
    game = await service.game_after("p1", "na", datetime(2026, 12, 30, 20, tzinfo=UTC))
    assert game["id"] == "next" and api.asked == ["next"]


async def test_nothing_until_a_game_is_listed():
    api = Api([("old", ms(19, 0))])
    service = ValorantService(api, repo=None)
    assert (
        await service.game_after("p1", "na", datetime(2026, 12, 30, 20, tzinfo=UTC))
        is None
    )
    assert api.asked == []
