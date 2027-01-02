"""The Activity's rules, with no Discord or database code: what a sign-in
code and a token look like, and how long a token's owner is remembered
(decision 0019)."""

import re

DEFAULT_PORT = 8086  # on 127.0.0.1 only: Tailscale Funnel forwards to it
TOKEN_URL = "https://discord.com/api/oauth2/token"
ME_URL = "https://discord.com/api/users/@me"
SCOPES = ("identify",)  # who's signing in: nothing else is asked for
WHO_FOR = 10 * 60  # seconds a token's owner is remembered (no call each time)
WHO_KEEP = 500  # tokens remembered at most; the oldest go first
MAX_BODY = 1024  # bytes a request may send: a code is ~30 characters
# Calls to Discord the page may cause a minute, together. Anyone can reach the
# page, and Discord blocks an address that sends it too many bad requests,
# which would take the bot (same address) down with it.
CALLS_PER_MINUTE = 60

_CODE = re.compile(r"[A-Za-z0-9_-]{10,100}")
_TOKEN = re.compile(r"[A-Za-z0-9._-]{10,200}")


def port(text: str | None) -> int:
    """ACTIVITY_PORT from .env, or the default when it's unset or not a port."""
    if text and text.strip().isdigit() and 1024 <= int(text) <= 65535:
        return int(text)
    return DEFAULT_PORT


def valid_code(code: object) -> bool:
    """A sign-in code as Discord sends it, before it's passed on."""
    return isinstance(code, str) and _CODE.fullmatch(code) is not None


def bearer(header: str | None) -> str | None:
    """The token in an `Authorization: Bearer ...` header, if it looks like one."""
    if not header or not header.startswith("Bearer "):
        return None
    token = header.removeprefix("Bearer ").strip()
    return token if _TOKEN.fullmatch(token) else None


def snowflake(value: object) -> int | None:
    """A Discord id the page sent (a server or channel, as text), or None."""
    if isinstance(value, str) and value.isascii() and value.isdigit():
        if len(value) <= 20:
            return int(value)
    return None
