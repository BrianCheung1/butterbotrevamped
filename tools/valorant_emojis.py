"""Make the Valorant emoji images: every agent, rank and gun from valorant-api.com
(a free community site with Riot's game art), sized for Discord emojis, into
butterbot/features/valorant/emojis/. The bot uploads any that are missing as
its own emojis when it starts (core.app_emojis).

Run it again when a new agent or gun comes out:

    .venv/bin/python tools/valorant_emojis.py

Files are named as the emojis will be: agent_jett, rank_19 (Diamond 2: the API's
tier number), gun_vandal. An image whose emoji is already uploaded isn't
uploaded again: delete that emoji in the Developer Portal to replace it."""

import io
import json
import re
import sys
import urllib.request
from pathlib import Path

from PIL import Image, ImageFilter

API = "https://valorant-api.com/v1/"
MEDIA = "https://media.valorant-api.com/"
OUT = Path(__file__).resolve().parent.parent / "butterbot/features/valorant/emojis"
SIZE = 128  # Discord shows emojis at 22-48 px; 128 stays sharp and small


def fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "butterbot-emojis"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def data(path: str):
    return json.loads(fetch(API + path))["data"]


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def square(img: Image.Image, fill: float) -> Image.Image:
    """The shape, trimmed, scaled to `fill` of a SIZE square and centred."""
    img = img.crop(img.getbbox())
    k = SIZE * fill / max(img.size)
    size = (max(1, round(img.width * k)), max(1, round(img.height * k)))
    tile = Image.new("RGBA", (SIZE, SIZE))
    img = img.resize(size, Image.LANCZOS)
    tile.alpha_composite(img, ((SIZE - img.width) // 2, (SIZE - img.height) // 2))
    return tile


def outlined(img: Image.Image, width: int) -> Image.Image:
    """A dark outline, so the white gun silhouettes show on light themes."""
    img = img.crop(img.getbbox())
    pad = width + 1
    canvas = Image.new("RGBA", (img.width + 2 * pad, img.height + 2 * pad))
    canvas.alpha_composite(img, (pad, pad))
    edge = canvas.getchannel("A").filter(ImageFilter.MaxFilter(width * 2 + 1))
    back = Image.new("RGBA", canvas.size, (24, 26, 30, 255))
    back.putalpha(edge)
    back.alpha_composite(canvas)
    return back


def save(name: str, url: str, make) -> None:
    if not url or not url.startswith(MEDIA):
        print(f"skipped {name}: no image")
        return
    img = Image.open(io.BytesIO(fetch(url))).convert("RGBA")
    make(img).save(OUT / f"{name}.png", optimize=True)
    print(name)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    for agent in data("agents?isPlayableCharacter=true"):
        save(f"agent_{slug(agent['displayName'])}", agent["displayIconSmall"],
             lambda img: square(img, 1.0))  # fmt: skip
    tiers = data("competitivetiers")[-1]["tiers"]  # the current set
    for tier in tiers:
        if tier["tier"] in (1, 2):  # unused
            continue
        save(
            f"rank_{tier['tier']}", tier.get("smallIcon"), lambda img: square(img, 0.96)
        )
    for gun in data("weapons"):
        save(f"gun_{slug(gun['displayName'])}", gun.get("killStreamIcon"),
             lambda img: square(outlined(img, 8), 0.96))  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
