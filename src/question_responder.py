"""Generate natural answers for job application form questions."""

from __future__ import annotations

import logging
import os

import openai
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from src.config import load_profile
from src.models import UserProfile

logger = logging.getLogger(__name__)


def classify_question(q: str) -> str:
    """Classify a form question using deterministic keyword rules."""
    text = q.lower().strip()
    words = text.split()
    if any(token in text for token in ["salary", "compensation", "expected", "ctc", "pay"]):
        return "salary"
    if any(token in text for token in ["years", "how many", "number", "count", "how long"]):
        return "numeric"
    if any(text.startswith(prefix) for prefix in ["are you", "do you", "will you", "have you", "can you"]):
        return "yes_no"
    if len(words) < 8:
        return "short_text"
    return "long_text"


class QuestionResponder:
    """Answer application form questions from a validated user profile."""

    def __init__(self, profile: UserProfile, groq_api_key: str) -> None:
        """Initialize the responder."""
        self.profile = profile
        self.groq_api_key = groq_api_key
        self.client = openai.OpenAI(base_url="https://api.groq.com/openai/v1", api_key=groq_api_key)

    def answer(self, question: str, field_type: str | None = None, max_words: int = 80) -> str:
        """Return a raw answer string for a form question."""
        custom = self._custom_answer(question)
        if custom is not None:
            return custom

        question_type = field_type or classify_question(question)
        try:
            return self._call_groq(question, question_type, max_words).strip().strip('"').strip("'")
        except Exception as exc:
            logger.warning("Groq question answering failed: %s", exc)
            return self.profile.custom_answers.get("default_fallback", "Please refer to my attached resume for details.")

    def _custom_answer(self, question: str) -> str | None:
        """Return a matching custom answer when one exists."""
        normalized = question.lower()
        for key, value in self.profile.custom_answers.items():
            if key.lower() in normalized:
                return value
        return None

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((openai.RateLimitError, openai.APIConnectionError)),
    )
    def _call_groq(self, question: str, question_type: str, max_words: int) -> str:
        """Call Groq to generate a concise form answer."""
        system = self._system_prompt(question_type)
        user = (
            f'The form asks: "{question}"\n'
            f"Write a natural first-person answer in under {max_words} words.\n"
            "Return only the answer text. No labels, no quotes, no preamble."
        )
        response = self.client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            temperature=0.7,
            max_tokens=200,
        )
        content = response.choices[0].message.content
        return content or self.profile.custom_answers.get("default_fallback", "Please refer to my attached resume for details.")

    def _system_prompt(self, question_type: str) -> str:
        """Build the system prompt from the candidate profile."""
        projects = "\n".join(f"- {project}" for project in self.profile.key_projects)
        skills = ", ".join(self.profile.skills)
        return f"""You answer job application form questions for this candidate.

Name: {self.profile.full_name}
Role: {self.profile.current_role}
Years Experience: {self.profile.years_experience}
Location: {self.profile.location}
Notice Period: {self.profile.notice_period}
Question Type: {question_type}
Skills: {skills}
Projects:
{projects}

Rules:
- Be truthful and concise.
- Use first person.
- Do not start every answer with I.
- Do not sound like a cover letter.
- Answer only what is asked."""


if __name__ == "__main__":
    api_key = os.getenv("GROQ_API_KEY", "")
    profile = load_profile()
    responder = QuestionResponder(profile, api_key)
    print(responder.answer("How many years of Python experience do you have?", max_words=20))


__all__ = ["QuestionResponder", "classify_question"]
