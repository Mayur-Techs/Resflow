"""AutoApply Engine entrypoint."""

from __future__ import annotations

import asyncio
import logging
import random
from logging.handlers import RotatingFileHandler

from playwright.async_api import async_playwright

from src.applier import JobApplier
from src.config import get_settings, load_profile
from src.evaluator import JobEvaluator
from src.inbox_monitor import InboxMonitor
from src.models import ApplicationStatus
from src.notifier import DiscordNotifier
from src.prep_engine import InterviewPrepEngine
from src.question_responder import QuestionResponder
from src.scheduler import FollowUpScheduler
from src.scraper import LinkedInScraper
from src.tracker import ApplicationTracker


async def main() -> None:
    """Run the AutoApply Engine."""
    settings = get_settings()
    settings.LOG_PATH.parent.mkdir(parents=True, exist_ok=True)

    handler = RotatingFileHandler(settings.LOG_PATH, maxBytes=5_000_000, backupCount=3)
    logging.basicConfig(
        level=logging.INFO,
        handlers=[handler, logging.StreamHandler()],
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    logger = logging.getLogger("main")

    profile = load_profile()
    tracker = ApplicationTracker(
        db_path=str(settings.DB_PATH),
        sheets_id=settings.GOOGLE_SHEETS_ID,
        credentials_path=str(settings.GMAIL_OAUTH_CREDENTIALS_PATH),
    )
    await tracker.initialize()

    notifier = DiscordNotifier(settings.DISCORD_WEBHOOK_URL)
    prep_engine = InterviewPrepEngine(settings.GROQ_API_KEY, notifier)
    responder = QuestionResponder(profile, settings.GROQ_API_KEY)
    evaluator = JobEvaluator(profile, settings.GROQ_API_KEY)
    applier = JobApplier(responder, settings.RESUME_PATH, settings.SAFE_MODE)
    inbox_monitor = InboxMonitor(
        credentials_path=str(settings.GMAIL_OAUTH_CREDENTIALS_PATH),
        token_path=str(settings.GMAIL_TOKEN_PATH),
        groq_api_key=settings.GROQ_API_KEY,
        tracker=tracker,
        notifier=notifier,
        prep_engine=prep_engine,
        email_address=settings.LINKEDIN_EMAIL,
    )
    scheduler = FollowUpScheduler(tracker, notifier, settings.GROQ_API_KEY)

    asyncio.create_task(inbox_monitor.monitor())
    asyncio.create_task(scheduler.start())

    await notifier.notify(
        "APPLIED",
        "System",
        "AutoApply Engine",
        extra="\U0001f916 Engine started. SAFE_MODE=" + str(settings.SAFE_MODE),
    )

    scraper = LinkedInScraper(
        email=settings.LINKEDIN_EMAIL,
        password=settings.LINKEDIN_PASSWORD,
        target_roles=profile.target_roles,
        target_locations=profile.target_locations,
        tracker=tracker,
        daily_limit=settings.MAX_APPLICATIONS_PER_DAY,
    )

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=False, slow_mo=50)
        context = await browser.new_context()
        page = await context.new_page()
        daily_count = 0

        async for job in scraper.discover_with_page(page):
            if daily_count >= settings.MAX_APPLICATIONS_PER_DAY:
                logger.info("Daily limit reached: %s applications.", daily_count)
                break

            try:
                eval_result = await evaluator.evaluate(job.id, job.title, job.company, job.description)
                if eval_result.match_score < settings.MIN_MATCH_SCORE or not eval_result.is_qualified:
                    logger.info("SKIP (%s/100): %s at %s", eval_result.match_score, job.title, job.company)
                    await tracker.record_skip(job, eval_result.match_score)
                    continue

                logger.info("APPLY (%s/100): %s at %s", eval_result.match_score, job.title, job.company)
                app_result = await applier.apply(job, page)
                await tracker.record_application(
                    job_id=str(job.id),
                    url_hash=job.url_hash,
                    company=job.company,
                    role=job.title,
                    platform=app_result.form_platform.value,
                    match_score=eval_result.match_score,
                    status=app_result.status.value,
                    applied_at=app_result.applied_at.isoformat() if app_result.applied_at else None,
                    failure_reason=app_result.failure_reason,
                    apply_url=str(job.apply_url),
                )
                await notifier.notify(
                    event_type=app_result.status.value,
                    company=job.company,
                    role=job.title,
                    match_score=eval_result.match_score,
                    url=str(job.apply_url),
                )
                if app_result.status == ApplicationStatus.APPLIED:
                    daily_count += 1
            except Exception as exc:
                logger.error("Error processing %s at %s: %s", job.title, job.company, exc, exc_info=True)
                continue

            await asyncio.sleep(random.uniform(settings.APPLY_DELAY_MIN_SECONDS, settings.APPLY_DELAY_MAX_SECONDS))

        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
