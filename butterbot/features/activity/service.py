"""The Activity's back end (decision 0019): trades Discord's sign-in code for
a token (the client secret never leaves the server), finds who a token
belongs to, and reads their money."""

import time
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass

import aiohttp

from butterbot.features.activity import rules
from butterbot.features.economy.service import EconomyService


class SignInFailed(Exception):
    """Discord didn't take the code or the token: the page asks to reopen."""


class Busy(Exception):
    """Too many calls to Discord this minute: the page asks to wait."""


@dataclass(frozen=True)
class Me:
    user_id: int
    name: str
    wallet: int
    bank: int
    bank_cap: int
    streak: int

    def as_json(self) -> dict:
        return {
            "id": str(self.user_id),  # a JavaScript number can't hold an id
            "name": self.name,
            "wallet": self.wallet,
            "bank": self.bank,
            "bank_cap": self.bank_cap,
            "streak": self.streak,
        }


class ActivityService:
    def __init__(
        self,
        economy: EconomyService,
        client_id: Callable[[], int | None],
        secret: str,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.economy, self.client_id, self.secret = economy, client_id, secret
        self.clock = clock
        self._who: OrderedDict[str, tuple[int, str, float]] = OrderedDict()
        self._calls: deque[float] = deque()  # when each recent Discord call went
        self._session: aiohttp.ClientSession | None = None

    def _spend(self) -> None:
        """Count a call to Discord, or refuse past CALLS_PER_MINUTE."""
        now = self.clock()
        while self._calls and now - self._calls[0] >= 60:
            self._calls.popleft()
        if len(self._calls) >= rules.CALLS_PER_MINUTE:
            raise Busy()
        self._calls.append(now)

    def _http(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=10)
            )
        return self._session

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()

    async def exchange(self, code: str) -> str:
        """The access token for a sign-in code from the page."""
        client_id = self.client_id()
        if client_id is None or not rules.valid_code(code):
            raise SignInFailed("bad code")
        form = {
            "client_id": str(client_id),
            "client_secret": self.secret,
            "grant_type": "authorization_code",
            "code": code,
        }
        self._spend()
        try:
            async with self._http().post(rules.TOKEN_URL, data=form) as response:
                body = await response.json(content_type=None)
                status = response.status
        except (aiohttp.ClientError, TimeoutError, ValueError) as e:
            raise SignInFailed(f"token exchange: {type(e).__name__}") from e
        token = body.get("access_token") if isinstance(body, dict) else None
        if status != 200 or not isinstance(token, str):
            raise SignInFailed(f"token exchange answered {status}")
        return token

    async def who(self, token: str) -> tuple[int, str]:
        """(user id, display name) of a token's owner, remembered a while."""
        now = self.clock()
        if (seen := self._who.get(token)) and now - seen[2] < rules.WHO_FOR:
            return seen[0], seen[1]
        headers = {"Authorization": f"Bearer {token}"}
        self._spend()
        try:
            async with self._http().get(rules.ME_URL, headers=headers) as response:
                body = await response.json(content_type=None)
                status = response.status
        except (aiohttp.ClientError, TimeoutError, ValueError) as e:
            raise SignInFailed(f"who: {type(e).__name__}") from e
        if status != 200 or not isinstance(body, dict) or "id" not in body:
            raise SignInFailed(f"who answered {status}")
        user_id = int(body["id"])
        name = body.get("global_name") or body.get("username") or "You"
        self._who[token] = (user_id, name, now)
        self._who.move_to_end(token)
        while len(self._who) > rules.WHO_KEEP:
            self._who.popitem(last=False)
        return user_id, name

    async def me(self, token: str) -> Me:
        user_id, name = await self.who(token)
        profile = await self.economy.profile(user_id)
        return Me(
            user_id,
            name,
            profile.wallet,
            profile.bank.balance,
            profile.bank.cap,
            profile.streak,
        )
