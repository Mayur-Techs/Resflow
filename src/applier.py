"""Application form filling with async Playwright."""

from __future__ import annotations

import asyncio
import logging
import random
from pathlib import Path

from playwright.async_api import Locator, Page

from src.models import ApplicationResult, ApplicationStatus, FormPlatform, JobListing
from src.question_responder import QuestionResponder, classify_question
from src.stealth import apply_stealth

logger = logging.getLogger(__name__)


def detect_platform(url: str) -> FormPlatform:
    """Detect a form platform from a URL."""
    normalized = url.lower()
    if "greenhouse.io" in normalized:
        return FormPlatform.GREENHOUSE
    if "lever.co" in normalized:
        return FormPlatform.LEVER
    if "myworkdayjobs.com" in normalized:
        return FormPlatform.WORKDAY
    if "linkedin.com" in normalized:
        return FormPlatform.LINKEDIN
    return FormPlatform.UNKNOWN


async def type_answer(page: Page, selector: str, text: str) -> None:
    """Type text into a selector with human-like timing."""
    await page.click(selector)
    await page.keyboard.press("Control+A")
    await page.keyboard.press("Backspace")
    for char in text:
        await page.keyboard.type(char)
        await asyncio.sleep(random.uniform(0.035, 0.090))
        if char in ".!,":
            await asyncio.sleep(random.uniform(0.2, 0.4))


class JobApplier:
    """Fill and submit application forms."""

    def __init__(self, responder: QuestionResponder, resume_path: Path, safe_mode: bool = True) -> None:
        """Initialize the applier."""
        self.responder = responder
        self.resume_path = Path(resume_path)
        self.safe_mode = safe_mode

    async def apply(self, job: JobListing, page: Page, resume_path: Path | None = None) -> ApplicationResult:
        """Apply to a job using the provided browser page."""
        platform = detect_platform(str(job.apply_url))
        try:
            await page.goto(str(job.apply_url), wait_until="domcontentloaded")
            await apply_stealth(page)
            await page.wait_for_load_state("networkidle", timeout=30000)

            await self._fill_form_fields(page)
            await self._upload_resume(page, resume_path or self.resume_path)

            if self.safe_mode:
                await asyncio.to_thread(
                    input,
                    f"\nReady to submit to {job.company}. Press Enter to submit (Ctrl+C to skip): ",
                )

            await self._click_submit(page)
            await page.wait_for_load_state("networkidle", timeout=30000)
            return ApplicationResult(job_id=job.id, status=ApplicationStatus.APPLIED, form_platform=platform)
        except Exception as exc:
            logger.warning("Application failed for %s at %s: %s", job.title, job.company, exc)
            return ApplicationResult(
                job_id=job.id,
                status=ApplicationStatus.FAILED,
                failure_reason=str(exc),
                form_platform=platform,
            )

    async def _fill_form_fields(self, page: Page) -> None:
        """Find fillable fields and answer them."""
        selectors = ["input:not([type='hidden']):not([type='file']):not([type='submit'])", "textarea"]
        for base_selector in selectors:
            fields = page.locator(base_selector)
            count = await fields.count()
            for index in range(count):
                field = fields.nth(index)
                if not await self._is_fillable(field):
                    continue
                selector = f"{base_selector} >> nth={index}"
                label = await self._field_label(page, field)
                if not label:
                    continue
                answer = self.responder.answer(label, classify_question(label))
                if answer:
                    await type_answer(page, selector, answer)
                    await asyncio.sleep(random.uniform(0.2, 0.6))

        selects = page.locator("select")
        count = await selects.count()
        for index in range(count):
            field = selects.nth(index)
            if not await self._is_fillable(field):
                continue
            label = await self._field_label(page, field)
            if not label:
                continue
            answer = self.responder.answer(label, classify_question(label))
            await self._select_best_option(field, answer)

    async def _upload_resume(self, page: Page, resume_path: Path) -> None:
        """Upload the configured resume to the first visible file input."""
        if not resume_path.exists():
            raise FileNotFoundError(f"Resume file does not exist: {resume_path}")
        file_input = page.locator('input[type="file"]').first
        if await file_input.count():
            await file_input.set_input_files(str(resume_path))

    async def _click_submit(self, page: Page) -> None:
        """Click the best available submit button."""
        selectors = [
            'button[type="submit"]',
            'input[type="submit"]',
            'button:has-text("Submit")',
            'button:has-text("Apply")',
            'button:has-text("Send")',
        ]
        for selector in selectors:
            button = page.locator(selector).first
            if await button.count() and await button.is_enabled():
                await button.click()
                return
        raise RuntimeError("No enabled submit button found")

    async def _field_label(self, page: Page, field: Locator) -> str:
        """Extract a useful label for a form field."""
        for attribute in ["aria-label", "placeholder", "name", "id"]:
            value = await field.get_attribute(attribute)
            if value:
                return " ".join(value.replace("_", " ").replace("-", " ").split())

        field_id = await field.get_attribute("id")
        if field_id:
            label = page.locator(f'label[for="{field_id}"]').first
            if await label.count():
                text = (await label.inner_text()).strip()
                if text:
                    return " ".join(text.split())

        parent = field.locator("xpath=ancestor::*[self::label or self::div or self::fieldset][1]")
        if await parent.count():
            text = (await parent.inner_text()).strip()
            return " ".join(text.split()[:30])
        return ""

    async def _is_fillable(self, field: Locator) -> bool:
        """Return whether a field can be filled."""
        try:
            return await field.is_visible() and await field.is_enabled()
        except Exception:
            return False

    async def _select_best_option(self, field: Locator, answer: str) -> None:
        """Select an option whose label best matches the generated answer."""
        options = field.locator("option")
        count = await options.count()
        answer_lower = answer.lower()
        for index in range(count):
            option = options.nth(index)
            label = (await option.inner_text()).strip()
            value = await option.get_attribute("value")
            if label and label.lower() in answer_lower:
                await field.select_option(value=value or label)
                return
        if count > 1:
            value = await options.nth(1).get_attribute("value")
            label = (await options.nth(1).inner_text()).strip()
            await field.select_option(value=value or label)


__all__ = ["JobApplier", "detect_platform", "type_answer"]
