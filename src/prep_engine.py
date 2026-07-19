"""Interview preparation sheet generation."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path

import openai
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from src.notifier import DiscordNotifier

logger = logging.getLogger(__name__)


class InterviewPrepEngine:
    """Generate and send interview preparation sheets."""

    def __init__(self, groq_api_key: str, notifier: DiscordNotifier) -> None:
        """Initialize the prep engine."""
        self.notifier = notifier
        self.client = openai.AsyncOpenAI(base_url="https://api.groq.com/openai/v1", api_key=groq_api_key)

    async def generate_and_send(self, role: str, company: str, job_description: str) -> str:
        """Generate, save, and send an interview prep sheet."""
        try:
            content = await self._generate_once(role, company, job_description)
        except Exception as exc:
            logger.warning("Interview prep generation failed: %s", exc)
            content = self._fallback_prep(role, company)

        filename = self._filename(company)
        Path(filename).write_text(content, encoding="utf-8")

        chunks = [content[index : index + 1800] for index in range(0, len(content), 1800)] or [content]
        for index, chunk in enumerate(chunks, start=1):
            await self.notifier.notify(
                event_type="INTERVIEW",
                company=company,
                role=role,
                extra=f"**Prep Sheet Part {index}/{len(chunks)}:**\n{chunk}",
            )
        return content

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((openai.RateLimitError, openai.APIConnectionError)),
    )
    async def _generate_once(self, role: str, company: str, job_description: str) -> str:
        """Call Groq once to generate the prep sheet."""
        system = "You are a senior technical interview coach with deep expertise in software engineering hiring."
        is_senior = any(word in role.lower() for word in ["senior", "lead", "principal", "architect", "staff"])
        design_section = "## System Design\nGenerate 1 system design question appropriate for this role." if is_senior else ""
        user = f"""Generate a complete interview prep sheet.

Role: {role}
Company: {company}
Job Description: {job_description[:1500] if job_description else "Not available"}

Format as Markdown with exactly these sections:

## Technical Questions
List 10 technical interview questions specific to this role and tech stack.
Include expected answer depth for each.

## Behavioural Questions
List 5 STAR-format behavioural questions aligned to this company type.

{design_section}

## Tech Stack to Review
Bullet list of specific technologies, concepts, and tools to study based on the job description.

## Salary Negotiation
One paragraph with specific salary anchoring advice for this role and market.
Include a concrete number range to cite first."""
        response = await self.client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            temperature=0.6,
            max_tokens=2000,
        )
        return response.choices[0].message.content or self._fallback_prep(role, company)

    def _fallback_prep(self, role: str, company: str) -> str:
        """Return a useful fallback prep sheet when Groq fails."""
        return f"""# Interview Prep: {role} at {company}

## Technical Questions
- Review Python async fundamentals, API design, database modeling, testing, and deployment.

## Behavioural Questions
- Prepare STAR stories for ownership, debugging, project delivery, stakeholder communication, and learning quickly.

## Tech Stack to Review
- Python, FastAPI, asyncio, SQL, Docker, CI/CD, Playwright, and LLM API integration.

## Salary Negotiation
Anchor around the role's market range and connect the number to measurable backend and automation impact."""

    def _filename(self, company: str) -> str:
        """Create a safe prep filename."""
        safe_company = "".join(char.lower() if char.isalnum() else "_" for char in company).strip("_") or "company"
        date_text = datetime.now(timezone.utc).strftime("%Y%m%d")
        return f"prep_{safe_company}_{date_text}.md"


__all__ = ["InterviewPrepEngine"]
