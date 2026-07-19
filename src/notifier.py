"""Discord webhook notifications."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta, timezone, tzinfo
from typing import Mapping

import aiohttp

from src.models import NotificationEventType, utc_now

logger = logging.getLogger(__name__)
IST: tzinfo = timezone(timedelta(hours=5, minutes=30))


class DiscordNotifier:
    """Send lifecycle events to a Discord webhook."""

    EMOJI_MAP: Mapping[str, str] = {
        "APPLIED": "\u2705",
        "FAILED": "\u26a0\ufe0f",
        "REJECTED": "\u274c",
        "INTERVIEW": "\U0001f3af",
        "FOLLOW_UP": "\U0001f4e7",
        "FOLLOW_UP_SENT": "\U0001f4e7",
        "GHOST": "\U0001f47b",
    }

    def __init__(self, webhook_url: str) -> None:
        """Initialize the notifier with a webhook URL."""
        self.webhook_url = webhook_url

    async def notify(
        self,
        event_type: str | NotificationEventType,
        company: str,
        role: str,
        match_score: int | None = None,
        url: str | None = None,
        extra: str | None = None,
    ) -> None:
        """Send a Discord notification and never raise on failure."""
        if not self.webhook_url:
            return

        event = event_type.value if isinstance(event_type, NotificationEventType) else str(event_type)
        emoji = self.EMOJI_MAP.get(event, "[INFO]")
        score_text = f" | Score: {match_score}/100" if match_score is not None else ""
        content = f"{emoji} {event} | {role} at {company}{score_text}"
        if url:
            content += f"\n{url}"
        if extra:
            content += f"\n{extra}"
        content += f"\nUTC: {utc_now().astimezone(IST).isoformat()}"

        payload: Mapping[str, str] = {"content": content[:1900]}
        try:
            await self._post(payload)
        except Exception as exc:
            logger.warning("Discord notification failed: %s", exc)

    async def _post(self, payload: Mapping[str, str]) -> None:
        """Post a payload, retrying once for HTTP 429."""
        async with aiohttp.ClientSession() as session:
            async with session.post(self.webhook_url, json=payload) as response:
                if response.status == 429:
                    await asyncio.sleep(1)
                    async with session.post(self.webhook_url, json=payload) as retry_response:
                        if retry_response.status >= 400:
                            logger.warning("Discord retry failed with status %s", retry_response.status)
                    return
                if response.status >= 400:
                    logger.warning("Discord post failed with status %s", response.status)


__all__ = ["DiscordNotifier"]
