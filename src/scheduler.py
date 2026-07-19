"""Scheduled follow-up drafting."""

from __future__ import annotations

import asyncio
import logging

import openai
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from src.notifier import DiscordNotifier
from src.tracker import ApplicationTracker

logger = logging.getLogger(__name__)


class FollowUpScheduler:
    """Schedule day-3 and day-5 follow-up drafting."""

    def __init__(self, tracker: ApplicationTracker, notifier: DiscordNotifier, groq_api_key: str) -> None:
        """Initialize scheduler dependencies."""
        self.tracker = tracker
        self.notifier = notifier
        self.client = openai.AsyncOpenAI(base_url="https://api.groq.com/openai/v1", api_key=groq_api_key)

    async def _generate_followup_email(self, company: str, role: str, days: int) -> str:
        """Generate a short professional follow-up email."""
        try:
            return await self._generate_followup_email_once(company, role, days)
        except Exception as exc:
            logger.warning("Follow-up generation failed: %s", exc)
            return (
                f"Hi {company} team,\n\n"
                f"I wanted to follow up on my application for the {role} role submitted {days} days ago. "
                "I remain very interested and would be happy to share any additional information.\n\n"
                "Best regards"
            )

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((openai.RateLimitError, openai.APIConnectionError)),
    )
    async def _generate_followup_email_once(self, company: str, role: str, days: int) -> str:
        """Call Groq once to draft a follow-up."""
        response = await self.client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[
                {"role": "system", "content": "Write a brief professional follow-up email for a job application."},
                {
                    "role": "user",
                    "content": (
                        f"I applied to {role} at {company} {days} days ago. No response yet. "
                        "Write a polite follow-up under 100 words. First person. Not pushy."
                    ),
                },
            ],
            temperature=0.5,
            max_tokens=180,
        )
        return (response.choices[0].message.content or "").strip()

    async def _run_followups(self, days: int) -> None:
        """Draft and mark all due follow-ups."""
        records = await self.tracker.get_followup_due(days=days)
        for record in records:
            try:
                email_text = await self._generate_followup_email(record["company"], record["role"], days)
                await self.tracker.mark_followup_sent(record["id"], days)
                await self.notifier.notify(
                    event_type="FOLLOW_UP_SENT",
                    company=record["company"],
                    role=record["role"],
                    extra=f"Day {days} follow-up drafted:\n{email_text[:200]}...",
                )
                if days == 5:
                    await self.tracker.update_status(record["id"], "GHOST")
            except Exception as exc:
                logger.exception("Follow-up processing failed for %s: %s", record["id"], exc)

    async def start(self) -> None:
        """Start UTC scheduled follow-up jobs and keep them alive."""
        scheduler = AsyncIOScheduler(timezone="UTC")
        scheduler.add_job(self._run_followups, "cron", hour=9, minute=0, args=[3], id="day3_followup")
        scheduler.add_job(self._run_followups, "cron", hour=9, minute=0, args=[5], id="day5_followup")
        scheduler.start()
        while True:
            await asyncio.sleep(3600)


__all__ = ["FollowUpScheduler"]
