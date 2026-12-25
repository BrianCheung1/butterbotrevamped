"""Draw the score-line emoji images in the π emoji's style (a white symbol on a
rounded coloured tile): `blaze` (4/20, a cannabis leaf on green) and `goose_egg`
(a game finished with 0 kills, an egg with a 0 on grey). Writes them to
butterbot/features/valorant/emojis/, which the bot uploads at startup.

    .venv/bin/python tools/score_emojis.py
"""

import math
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[1] / "butterbot/features/valorant/emojis"
SIZE, SCALE = 128, 4  # drawn 4x larger, then shrunk, for smooth edges
WHITE = (255, 255, 255, 255)


def tile(color: tuple[int, int, int]) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    """A rounded tile like the π emoji's: 4 px in from each edge, 22 px corners."""
    big = SIZE * SCALE
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    inset = 4 * SCALE
    draw.rounded_rectangle(
        (inset, inset, big - inset, big - inset), radius=22 * SCALE, fill=(*color, 255)
    )
    return image, draw


def save(image: Image.Image, name: str) -> None:
    image.resize((SIZE, SIZE), Image.LANCZOS).save(OUT / f"{name}.png")


def leaflet(cx: float, cy: float, angle: float, length: float, width: float):
    """A pointed leaflet from (cx, cy), `angle` degrees from straight up."""
    a = math.radians(angle)
    along = (math.sin(a), -math.cos(a))
    across = (math.cos(a), math.sin(a))
    points = []
    steps = 24
    for side in (1, -1):
        for i in range(steps + 1):
            t = i / steps if side == 1 else 1 - i / steps
            half = width / 2 * math.sin(math.pi * t) ** 0.8  # pointed at both ends
            d = length * t
            points.append(
                (
                    cx + along[0] * d + across[0] * half * side,
                    cy + along[1] * d + across[1] * half * side,
                )
            )
    return points


def blaze() -> None:
    image, draw = tile((46, 160, 67))
    s = SCALE
    base = (64 * s, 88 * s)
    # (angle from up, length, width): the middle one longest, then smaller pairs
    for angle, length, width in [
        (0, 62, 15),
        (32, 54, 14),
        (-32, 54, 14),
        (64, 42, 12),
        (-64, 42, 12),
        (100, 28, 9),
        (-100, 28, 9),
    ]:
        draw.polygon(leaflet(*base, angle, length * s, width * s), fill=WHITE)
    draw.line((base[0], base[1], base[0], 110 * s), fill=WHITE, width=5 * s)
    save(image, "blaze")


def goose_egg() -> None:
    image, draw = tile((120, 130, 145))
    s = SCALE
    # an egg: an ellipse, narrower above its middle
    cx, cy, rx, ry = 64 * s, 66 * s, 33 * s, 41 * s
    points = []
    for i in range(240):
        t = 2 * math.pi * i / 240
        y = math.sin(t)
        narrow = 0.82 if y < 0 else 1.0  # the top is pointier
        points.append((cx + rx * math.cos(t) * narrow, cy + ry * y))
    draw.polygon(points, fill=WHITE)
    # a bold 0 in the tile's grey
    draw.ellipse(
        (cx - 15 * s, cy - 19 * s, cx + 15 * s, cy + 21 * s),
        outline=(120, 130, 145, 255),
        width=9 * s,
    )
    save(image, "goose_egg")


if __name__ == "__main__":
    blaze()
    goose_egg()
    print(f"Wrote blaze.png and goose_egg.png to {OUT}")
