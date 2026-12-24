"""Make the TFT rank emoji images: each ranked tier's emblem from Community
Dragon (a community copy of Riot's League and TFT client art; TFT uses the
same ranked emblems), sized for Discord emojis, into
butterbot/features/tft/emojis/. The bot uploads any that are missing as its own
emojis when it starts (core.app_emojis).

    .venv/bin/python tools/tft_emojis.py

Files are named as the emojis will be: tft_gold, tft_challenger. An image
whose emoji is already uploaded isn't uploaded again: delete that emoji in the
Developer Portal to replace it."""

import io
import sys
import urllib.request
from pathlib import Path

from PIL import Image

EMBLEMS = (
    "https://raw.communitydragon.org/latest/plugins/rcp-fe-lol-static-assets/"
    "global/default/images/ranked-emblem/emblem-{tier}.png"
)
TIERS = ("iron", "bronze", "silver", "gold", "platinum", "emerald", "diamond",
         "master", "grandmaster", "challenger")  # fmt: skip
OUT = Path(__file__).resolve().parent.parent / "butterbot/features/tft/emojis"
SIZE = 128  # Discord shows emojis at 22-48 px; 128 stays sharp and small


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "butterbot-emojis"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def square(img: Image.Image) -> Image.Image:
    """The emblem, trimmed of its empty space, scaled into a SIZE square."""
    img = img.crop(img.getbbox())
    k = SIZE / max(img.size)
    img = img.resize((round(img.width * k), round(img.height * k)), Image.LANCZOS)
    tile = Image.new("RGBA", (SIZE, SIZE))
    tile.alpha_composite(img, ((SIZE - img.width) // 2, (SIZE - img.height) // 2))
    return tile


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for tier in TIERS:
        img = Image.open(io.BytesIO(fetch(EMBLEMS.format(tier=tier)))).convert("RGBA")
        square(img).save(OUT / f"tft_{tier}.png", optimize=True)
        print(f"tft_{tier}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
