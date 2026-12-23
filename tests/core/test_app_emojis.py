"""The bot's own emojis: uploaded once from image files, then looked up by name."""

import discord
import pytest

from butterbot.core import app_emojis


class Emoji:
    def __init__(self, name, id_):
        self.name, self.id = name, id_

    def __str__(self):
        return f"<:{self.name}:{self.id}>"


class Bot:
    def __init__(self, have=(), broken=()):
        self.have = [Emoji(n, i) for i, n in enumerate(have, 1)]
        self.broken, self.uploaded = set(broken), []

    async def fetch_application_emojis(self):
        return list(self.have)

    async def create_application_emoji(self, *, name, image):
        if name in self.broken:
            raise discord.HTTPException(
                type("R", (), {"status": 400, "reason": "x"})(), "bad"
            )
        self.uploaded.append(name)
        return Emoji(name, 900 + len(self.uploaded))


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(app_emojis, "_found", {})


async def test_only_missing_images_are_uploaded(tmp_path):
    for name in ("agent_jett", "rank_19", "gun_vandal"):
        (tmp_path / f"{name}.png").write_bytes(b"png")
    bot = Bot(have=["agent_jett"], broken=["gun_vandal"])
    assert app_emojis.get("rank_19") == ""  # nothing loaded yet: names alone
    assert await app_emojis.load(bot, tmp_path) == 1
    assert bot.uploaded == ["rank_19"]
    assert app_emojis.get("agent_jett") == "<:agent_jett:1>"
    assert app_emojis.get("rank_19") == "<:rank_19:901>"
    assert app_emojis.get("gun_vandal") == ""  # failed: tried again next start


def test_labels_and_menu_emojis():
    assert (
        app_emojis.labelled("<:pi:123456789012345678>", "Games pied")
        == "<:pi:123456789012345678> Games pied"
    )
    assert app_emojis.labelled("", "Games pied") == "Games pied"
    assert app_emojis.as_emoji("") is None
    assert app_emojis.as_emoji("<:pi:123456789012345678>").id == 123456789012345678
