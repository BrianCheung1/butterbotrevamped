"""Community Dragon's TFT data -> {riot id: name}, for units, items, augments and
traits.

The file is about 24 MB and parsing it takes about 100 MB, so the bot runs this
in a short-lived process (`python -m butterbot.features.tft.names`, the data on
stdin, the names as JSON on stdout) and only the small map stays in memory.
"""

import json
import sys


def build(data: bytes) -> dict[str, str]:
    """Every id with a name, from every set (old games keep old sets' ids)."""
    raw = json.loads(data)
    names: dict[str, str] = {}

    def add(entries) -> None:
        for entry in entries or []:
            api_name, name = entry.get("apiName"), entry.get("name")
            if api_name and name:
                names[api_name] = name

    add(raw.get("items"))
    sets = list(raw.get("setData") or []) + list((raw.get("sets") or {}).values())
    for one in sets:
        add(one.get("champions"))
        add(one.get("traits"))  # augments are in items; sets only list their ids
    return names


def main() -> None:
    names = build(sys.stdin.buffer.read())
    sys.stdout.write(json.dumps(names, separators=(",", ":")))


if __name__ == "__main__":
    main()
