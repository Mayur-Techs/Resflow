"""Compatibility helpers for playwright-stealth versions."""

from __future__ import annotations

from playwright.async_api import Page


async def apply_stealth(page: Page) -> None:
    """Apply playwright stealth evasions to a page."""
    try:
        from playwright_stealth import stealth_async

        await stealth_async(page)
        return
    except ImportError:
        from playwright_stealth import Stealth

        await Stealth().apply_stealth_async(page)


__all__ = ["apply_stealth"]

