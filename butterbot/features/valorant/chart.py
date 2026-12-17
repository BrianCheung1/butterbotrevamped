"""The /valorant mmr chart: RR after each game in the period, drawn with
Pillow. The rank boundaries are labelled lines, so the axes read as ranks.

Dates stay out of the picture: the embed shows them as Discord timestamps,
in each reader's own time zone."""

from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from butterbot.features.valorant import rules

WIDTH, HEIGHT = 640, 340  # narrow: Discord shrinks it less on a phone
LEFT, RIGHT, TOP, BOTTOM = 180, 30, 30, 84  # room for the axis labels
# Discord's dark theme. An image can't follow the reader's theme, so in light
# mode this shows as a dark panel; the labels are sized and coloured to read
# on it even when Discord shrinks the image to a phone's width.
BACKGROUND = (43, 45, 49)
GRID = (78, 82, 89)
FAINT = (55, 58, 64)
TEXT = (219, 222, 225)
MUTED = (181, 186, 193)
LINE = (88, 101, 242)
COLORS = {"win": (67, 181, 129), "loss": (240, 71, 71), "draw": MUTED}
LABEL_CHANGES_UP_TO = 25  # more games than this: dots only, no "+21" labels
IMMORTAL_ELO = (rules.IMMORTAL - 3) * 100  # rank lines stop here (RR uncapped)


def _font(size: int) -> ImageFont.ImageFont:
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # an old Pillow without scalable default fonts
        return ImageFont.load_default()


def _points(summary: rules.MMRSummary) -> list[tuple[int, str | None, int]]:
    """(elo, result, change) oldest first, starting before the first game;
    ranked games only (placement games have no RR)."""
    games = list(reversed(summary.rated))
    points = [(summary.start_elo, None, 0)]
    for m in games:
        change = m.get("last_change", 0) or 0
        points.append((m["elo"], rules.history_result(m), change))
    return points


def rr_chart(summary: rules.MMRSummary) -> bytes:
    """A PNG of RR over the period's games."""
    points = _points(summary)
    elos = [elo for elo, _, _ in points]
    low = min(elos) // 100 * 100
    high = -(-max(elos) // 100) * 100
    if high - low < 100:
        high = low + 100
    image = Image.new("RGB", (WIDTH, HEIGHT), BACKGROUND)
    draw = ImageDraw.Draw(image)
    small, label = _font(22), _font(26)
    plot_w, plot_h = WIDTH - LEFT - RIGHT, HEIGHT - TOP - BOTTOM

    # Headroom above the top line and below the bottom one, so a dot's
    # "+21" or "-18" there stays clear of the edge and the game numbers.
    pad = (high - low) * 0.08
    bottom, top = low - pad, high + pad

    def y_of(elo: float) -> float:
        return TOP + plot_h * (1 - (elo - bottom) / (top - bottom))

    def x_of(i: int) -> float:
        return LEFT + plot_w * (i / max(len(points) - 1, 1))

    # Y axis: a line where each rank starts, named after it, and a faint
    # line at 50 RR inside each rank.
    for boundary in range(low, high + 1, 100):
        y = y_of(boundary)
        draw.line([(LEFT, y), (WIDTH - RIGHT, y)], fill=GRID, width=2)
        if boundary <= IMMORTAL_ELO:
            name = rules.tier_name(rules.elo_tier(boundary))
        else:  # Immortal and up: RR keeps counting, there are no more 100s
            name = f"+{boundary - IMMORTAL_ELO} RR"
        draw.text((LEFT - 10, y), name, fill=TEXT, font=label, anchor="rm")
        if boundary < min(high, IMMORTAL_ELO):
            mid = y_of(boundary + 50)
            draw.line([(LEFT, mid), (WIDTH - RIGHT, mid)], fill=FAINT, width=1)
            draw.text((LEFT - 10, mid), "50 RR", fill=MUTED, font=small, anchor="rm")

    # X axis: game numbers, with "Start" for the RR before the first game.
    last = len(points) - 1
    step = max(1, last // 10)
    labelled = list(range(0, last + 1, step))
    if labelled[-1] != last:  # always number the newest game
        if len(labelled) > 1 and last - labelled[-1] < step:
            labelled.pop()  # closer than the step: the labels would overlap
        labelled.append(last)
    for i in labelled:
        text = "Start" if i == 0 else str(i)
        draw.text((x_of(i), HEIGHT - BOTTOM + 10), text, fill=MUTED, font=small,
                  anchor="mt")  # fmt: skip
    draw.text(
        (LEFT + plot_w / 2, HEIGHT - 20),
        "Games in this period, oldest to newest",
        fill=MUTED,
        font=small,
        anchor="mm",
    )

    # The RR line, then a dot per game coloured by result, with its RR change.
    xy = [(x_of(i), y_of(elo)) for i, (elo, _, _) in enumerate(points)]
    draw.line(xy, fill=LINE, width=3)
    for (x, y), (_, result, change) in zip(xy, points, strict=True):
        color = COLORS.get(result, MUTED)
        r = 6 if result else 5
        draw.ellipse([x - r, y - r, x + r, y + r], fill=color if result else BACKGROUND,
                     outline=color, width=2)  # fmt: skip
        if result and len(points) - 1 <= LABEL_CHANGES_UP_TO:
            above = change >= 0
            draw.text((x, y - 14 if above else y + 14), f"{change:+d}", fill=color,
                      font=small, anchor="mb" if above else "mt")  # fmt: skip
    out = BytesIO()
    image.save(out, format="PNG", optimize=True)
    return out.getvalue()
