"""Job fit evaluation through Groq."""

from __future__ import annotations

import json
import logging
import re
from uuid import UUID

import openai
from pydantic import BaseModel, Field, ValidationError
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from src.models import EvaluationResult, UserProfile

logger = logging.getLogger(__name__)


class EvaluationPayload(BaseModel):
    """Structured evaluation payload expected from the LLM."""

    match_score: int = Field(ge=0, le=100)
    reasoning: str
    ats_resume_summary: str


class JobEvaluator:
    """Score jobs against the candidate profile using Groq."""

    def __init__(self, profile: UserProfile, groq_api_key: str) -> None:
        """Initialize the evaluator."""
        self.profile = profile
        self.client = openai.AsyncOpenAI(base_url="https://api.groq.com/openai/v1", api_key=groq_api_key)

    async def evaluate(self, job_id: UUID, title: str, company: str, description: str) -> EvaluationResult:
        """Evaluate a job and return a safe fallback on failure."""
        try:
            return await self._evaluate_once(job_id, title, company, description)
        except Exception as exc:
            logger.warning("Evaluation failed after retries: %s", exc)
            return EvaluationResult(
                job_id=job_id,
                match_score=0,
                reasoning="Evaluation failed after retries.",
                ats_resume_summary="",
            )

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((openai.RateLimitError, openai.APIConnectionError, json.JSONDecodeError)),
    )
    async def _evaluate_once(self, job_id: UUID, title: str, company: str, description: str) -> EvaluationResult:
        """Call Groq once and validate the structured result."""
        system = "You are a job fit analyst. Evaluate strictly and objectively."
        user = f"""Score this job against the candidate profile.

CANDIDATE:
Name: {self.profile.full_name}
Role: {self.profile.current_role}
Experience: {self.profile.years_experience} years
Skills: {', '.join(self.profile.skills)}
Target Roles: {', '.join(self.profile.target_roles)}

JOB:
Title: {title}
Company: {company}
Description: {description[:2000]}

Return JSON with exactly these keys:
- match_score: integer 0-100
- reasoning: 2-3 sentence explanation
- ats_resume_summary: one paragraph ATS-optimized summary for this specific role"""

        response = await self.client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={"type": "json_object"},
            temperature=0.3,
            max_tokens=500,
        )
        raw = response.choices[0].message.content or ""
        payload = self._parse_payload(raw)
        return EvaluationResult(
            job_id=job_id,
            match_score=max(0, min(100, int(payload.match_score))),
            reasoning=payload.reasoning,
            ats_resume_summary=payload.ats_resume_summary,
        )

    def _parse_payload(self, raw: str) -> EvaluationPayload:
        """Parse and validate the LLM response."""
        try:
            return EvaluationPayload.model_validate_json(raw)
        except ValidationError:
            match = re.search(r"\{.*\}", raw, re.DOTALL)
            if match is None:
                raise json.JSONDecodeError("No JSON object found", raw, 0)
            try:
                return EvaluationPayload.model_validate_json(match.group())
            except ValidationError as exc:
                raise json.JSONDecodeError(str(exc), raw, 0) from exc


__all__ = ["EvaluationPayload", "JobEvaluator"]
