"""Merged pull requests from GitHub, and which of them this checkout contains."""

import asyncio
import os
import re
from dataclasses import dataclass

import aiohttp

from butterbot.core.logger import setup_logger

logger = setup_logger("PatchNotesGitHub")
USER_AGENT = "ButterBot patch notes (github.com/BrianCheung1/butterbotrevamped)"
# Waits between tries when GitHub is down or busy (5xx, 429, no connection).
RETRY_DELAYS = (2, 10)


class GitHubUnavailable(Exception):
    """GitHub didn't answer after every retry; the message says why."""


@dataclass(frozen=True)
class PullRequest:
    number: int
    title: str
    body: str
    url: str
    merge_sha: str
    merged_at: str


def repo_from_remote(url: str) -> str | None:
    """'owner/name' from a GitHub remote URL (https or ssh)."""
    match = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?/?$", url.strip())
    return match.group(1) if match else None


async def _git(*args: str) -> tuple[int, str]:
    try:
        proc = await asyncio.create_subprocess_exec(
            "git",
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except FileNotFoundError:
        return -1, ""
    out, _ = await proc.communicate()
    return proc.returncode, out.decode().strip()


class Git:
    """Asks the local checkout which commits it has."""

    async def repo(self) -> str | None:
        if os.getenv("GITHUB_REPO"):
            return os.getenv("GITHUB_REPO")
        code, url = await _git("remote", "get-url", "origin")
        return repo_from_remote(url) if code == 0 else None

    async def contains(self, sha: str) -> bool:
        """True if `sha` is part of the running code.

        Without git (e.g. a copy of the files), every merged PR counts.
        """
        code, _ = await _git("merge-base", "--is-ancestor", sha, "HEAD")
        if code == -1:
            return True
        return code == 0


class GitHub:
    API = "https://api.github.com"

    def __init__(self, token: str | None = None) -> None:
        self.token = token or os.getenv("GITHUB_TOKEN")

    async def merged_pulls(self, repo: str, limit: int = 50) -> list[PullRequest]:
        """The most recently updated PRs merged into main, newest first."""
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": USER_AGENT,
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        params = {
            "state": "closed",
            "base": "main",
            "sort": "updated",
            "direction": "desc",
            "per_page": str(limit),
        }
        data = await self._get_with_retries(
            f"{self.API}/repos/{repo}/pulls", params, headers
        )
        return [
            PullRequest(
                number=pr["number"],
                title=pr["title"],
                body=pr.get("body") or "",
                url=pr["html_url"],
                merge_sha=pr["merge_commit_sha"],
                merged_at=pr["merged_at"],
            )
            for pr in data
            if pr.get("merged_at")
        ]

    async def _get_with_retries(self, url: str, params: dict, headers: dict):
        """GET JSON, trying again when GitHub is down or busy. Other errors
        (e.g. 401, 404) raise at once: retrying won't fix them."""
        reason = ""
        for attempt, delay in enumerate((*RETRY_DELAYS, None), start=1):
            try:
                return await self._get(url, params, headers)
            except aiohttp.ClientResponseError as e:
                if e.status < 500 and e.status != 429:
                    raise
                reason = f"{e.status} {e.message}".strip()
            except (aiohttp.ClientConnectionError, TimeoutError) as e:
                reason = type(e).__name__
            if delay is None:
                break
            logger.info(f"GitHub {reason}; trying again in {delay}s ({attempt})")
            await asyncio.sleep(delay)
        raise GitHubUnavailable(f"GitHub didn't answer ({reason}).")

    async def _get(self, url: str, params: dict, headers: dict):
        timeout = aiohttp.ClientTimeout(total=15)
        async with (
            aiohttp.ClientSession(headers=headers, timeout=timeout) as session,
            session.get(url, params=params) as resp,
        ):
            resp.raise_for_status()
            return await resp.json()
