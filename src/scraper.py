"""LinkedIn job discovery using async Playwright."""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import AsyncGenerator
from urllib.parse import urlencode

from playwright.async_api import Browser, Locator, Page, Playwright, async_playwright

from src.models import JobListing
from src.stealth import apply_stealth
from src.tracker import ApplicationTracker

logger = logging.getLogger(__name__)


class LinkedInScraper:
    """Discover LinkedIn jobs that have not already been tracked."""

    def __init__(
        self,
        email: str,
        password: str,
        target_roles: list[str],
        target_locations: list[str],
        tracker: ApplicationTracker,
        daily_limit: int = 30,
    ) -> None:
        """Initialize the LinkedIn scraper."""
        self.email = email
        self.password = password
        self.target_roles = target_roles
        self.target_locations = target_locations
        self.tracker = tracker
        self.daily_limit = daily_limit
        self._playwright: Playwright | None = None

    async def _setup_browser(self) -> tuple[Browser, Page]:
        """Create a visible Chromium browser and stealth-enabled page."""
        self._playwright = await async_playwright().start()
        browser = await self._playwright.chromium.launch(headless=False, slow_mo=50)
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/126.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1280, "height": 800},
        )
        page = await context.new_page()
        await apply_stealth(page)
        return browser, page

    async def _login(self, page: Page) -> None:
        """Log into LinkedIn with configured credentials."""
        await page.goto("https://www.linkedin.com/login", wait_until="domcontentloaded")
        await page.fill("#username", self.email)
        await page.fill("#password", self.password)
        await page.click('[type="submit"]')
        await page.wait_for_url("**/feed/**", timeout=30000)

    async def _extract_job(self, page: Page, card: Locator) -> JobListing | None:
        """Extract a job listing from a LinkedIn job card."""
        try:
            title = await self._first_text(card, [".job-card-list__title", "a.job-card-container__link", "a"])
            company = await self._first_text(card, [".job-card-container__primary-description", ".artdeco-entity-lockup__subtitle"])
            link = await self._first_attribute(card, ["a.job-card-container__link", "a"], "href")
            if not title or not company or not link:
                return None

            apply_url = link if link.startswith("http") else f"https://www.linkedin.com{link}"
            await card.click()
            await page.wait_for_load_state("domcontentloaded")
            await asyncio.sleep(random.uniform(1, 2))
            description = await self._first_text(
                page.locator("body"),
                [".jobs-description-content__text", ".jobs-box__html-content", ".jobs-description"],
            )
            if not description:
                description = title

            raw_html = await card.evaluate("element => element.outerHTML")
            job = JobListing(
                title=title,
                company=company,
                description=description,
                apply_url=apply_url,
                source_board="LinkedIn",
                raw_html=str(raw_html),
            )
            if await self.tracker.is_duplicate(job.url_hash):
                return None
            return job
        except Exception as exc:
            logger.debug("Unable to extract LinkedIn job card: %s", exc)
            return None

    async def discover(self) -> AsyncGenerator[JobListing, None]:
        """Discover jobs using an owned browser session."""
        browser, page = await self._setup_browser()
        try:
            async for job in self.discover_with_page(page):
                yield job
        finally:
            await browser.close()
            if self._playwright is not None:
                await self._playwright.stop()
                self._playwright = None

    async def discover_with_page(self, page: Page) -> AsyncGenerator[JobListing, None]:
        """Discover jobs using an existing Playwright page."""
        await apply_stealth(page)
        if "linkedin.com/feed" not in page.url:
            await self._login(page)

        yielded = 0
        for role in self.target_roles:
            for location in self.target_locations:
                search_url = self._search_url(role, location)
                await page.goto(search_url, wait_until="domcontentloaded")
                await asyncio.sleep(random.uniform(3, 8))

                while yielded < self.daily_limit:
                    await self._scroll_results(page)
                    cards = page.locator(".job-card-container, .jobs-search-results__list-item")
                    count = await cards.count()
                    if count == 0:
                        break

                    for index in range(count):
                        job = await self._extract_job(page, cards.nth(index))
                        if job is not None:
                            yielded += 1
                            yield job
                            if yielded >= self.daily_limit:
                                return
                        await asyncio.sleep(random.uniform(1, 3))

                    if not await self._go_next(page):
                        break
                    await asyncio.sleep(random.uniform(3, 8))

    def _search_url(self, role: str, location: str) -> str:
        """Build a LinkedIn jobs search URL."""
        params = {
            "keywords": role,
            "location": location,
            "f_TPR": "r86400",
        }
        if location.lower() == "remote":
            params["f_WT"] = "2"
        return f"https://www.linkedin.com/jobs/search/?{urlencode(params)}"

    async def _scroll_results(self, page: Page) -> None:
        """Scroll the results pane to load job cards."""
        for _ in range(4):
            await page.mouse.wheel(0, 900)
            await asyncio.sleep(random.uniform(0.5, 1.2))

    async def _go_next(self, page: Page) -> bool:
        """Click the next page button when available."""
        selectors = [
            'button[aria-label="View next page"]',
            'button[aria-label="Next"]',
            ".artdeco-pagination__button--next",
        ]
        for selector in selectors:
            button = page.locator(selector).first
            if await button.count() and await button.is_enabled():
                await button.click()
                await page.wait_for_load_state("domcontentloaded")
                return True
        return False

    async def _first_text(self, root: Locator, selectors: list[str]) -> str:
        """Return the first non-empty text match from selector candidates."""
        for selector in selectors:
            locator = root.locator(selector).first
            if await locator.count():
                text = (await locator.inner_text()).strip()
                if text:
                    return " ".join(text.split())
        return ""

    async def _first_attribute(self, root: Locator, selectors: list[str], attribute: str) -> str:
        """Return the first non-empty attribute from selector candidates."""
        for selector in selectors:
            locator = root.locator(selector).first
            if await locator.count():
                value = await locator.get_attribute(attribute)
                if value:
                    return value
        return ""


__all__ = ["LinkedInScraper"]
