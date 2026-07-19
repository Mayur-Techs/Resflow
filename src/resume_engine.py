"""ATS resume tailoring and PDF export."""

from __future__ import annotations

import html
import logging
from datetime import datetime, timezone
from pathlib import Path

import openai
from playwright.async_api import async_playwright
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from src.models import UserProfile

logger = logging.getLogger(__name__)


class TailoredResume:
    """A generated resume artifact for one job."""

    def __init__(self, markdown_path: Path, pdf_path: Path, title: str) -> None:
        """Initialize generated resume metadata."""
        self.markdown_path = markdown_path
        self.pdf_path = pdf_path
        self.title = title


class ResumeTailor:
    """Create ATS-focused resumes from profile data and a job description."""

    def __init__(self, profile: UserProfile, groq_api_key: str, output_dir: Path = Path("data/generated_resumes")) -> None:
        """Initialize the resume tailoring engine."""
        self.profile = profile
        self.output_dir = output_dir
        self.groq_api_key = groq_api_key
        self.client = openai.AsyncOpenAI(base_url="https://api.groq.com/openai/v1", api_key=groq_api_key)

    async def tailor(self, role: str, company: str, job_description: str, base_resume_path: Path) -> TailoredResume:
        """Generate Markdown and PDF resume files tailored to a job."""
        self.output_dir.mkdir(parents=True, exist_ok=True)
        slug = self._slug(f"{company}_{role}_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}")
        markdown_path = self.output_dir / f"{slug}.md"
        pdf_path = self.output_dir / f"{slug}.pdf"
        try:
            if self.groq_api_key in {"", "x", "dry-run"}:
                content = self._fallback_markdown(role, company, job_description)
            else:
                content = await self._generate_markdown(role, company, job_description, base_resume_path)
        except Exception as exc:
            logger.warning("Resume tailoring failed, using deterministic fallback: %s", exc)
            content = self._fallback_markdown(role, company, job_description)
        markdown_path.write_text(content, encoding="utf-8")
        await self._write_pdf(content, pdf_path)
        return TailoredResume(markdown_path=markdown_path, pdf_path=pdf_path, title=f"{role} at {company}")

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((openai.RateLimitError, openai.APIConnectionError)),
    )
    async def _generate_markdown(self, role: str, company: str, job_description: str, base_resume_path: Path) -> str:
        """Call Groq to generate an ATS resume as Markdown."""
        system = (
            "You are an expert ATS resume writer for software and AI automation roles. "
            "Create truthful, concise, keyword-aligned resumes only from the candidate profile."
        )
        user = f"""Create a tailored one-page ATS resume in Markdown.

Candidate:
Name: {self.profile.full_name}
Current Role: {self.profile.current_role}
Email: {self.profile.email}
Phone: {self.profile.phone}
Location: {self.profile.location}
Experience: {self.profile.years_experience} years
Education: {self.profile.education}
Skills: {', '.join(self.profile.skills)}
Projects:
{chr(10).join('- ' + project for project in self.profile.key_projects)}
Base resume file selected: {base_resume_path.name}

Target Job:
Role: {role}
Company: {company}
Description:
{job_description[:3000]}

Rules:
- Do not invent companies, degrees, certifications, dates, or employers.
- Prioritize ATS keywords from the job description.
- Use first-person nowhere.
- Keep it concise, scannable, and suited to remote/foreign Python backend or AI automation jobs.
- Output only Markdown with sections: Header, Summary, Core Skills, Projects, Experience Highlights, Education."""
        response = await self.client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            temperature=0.35,
            max_tokens=1600,
        )
        return response.choices[0].message.content or self._fallback_markdown(role, company, job_description)

    async def _write_pdf(self, markdown_text: str, pdf_path: Path) -> None:
        """Render simple ATS Markdown into a PDF using Playwright."""
        html_text = self._markdown_to_html(markdown_text)
        try:
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch(headless=True)
                page = await browser.new_page()
                await page.set_content(html_text, wait_until="domcontentloaded")
                await page.pdf(path=str(pdf_path), format="A4", print_background=True, margin={"top": "0.4in", "right": "0.45in", "bottom": "0.45in", "left": "0.45in"})
                await browser.close()
        except Exception as exc:
            logger.warning("Playwright PDF export failed, using fallback PDF writer: %s", exc)
            self._write_basic_pdf(markdown_text, pdf_path)

    def _fallback_markdown(self, role: str, company: str, job_description: str) -> str:
        """Create a useful ATS resume without an LLM."""
        matched_skills = [skill for skill in self.profile.skills if skill.lower() in job_description.lower()]
        skills = matched_skills or self.profile.skills[:14]
        projects = "\n".join(f"- {project}" for project in self.profile.key_projects[:4])
        return f"""# {self.profile.full_name}
{self.profile.email} | {self.profile.phone} | {self.profile.location}

## Summary
Python AI Automation Engineer with {self.profile.years_experience} years of experience building async backends, automation systems, LLM integrations, and production workflows. Tailored for {role} at {company}, with emphasis on reliable Python delivery, API integrations, Playwright automation, and data-backed execution.

## Core Skills
{", ".join(skills)}

## Projects
{projects}

## Experience Highlights
- Built async Python automation pipelines using FastAPI, aiohttp, Playwright, Docker, and API integrations.
- Designed LLM-powered workflows for document intelligence, extraction, scoring, and operational automation.
- Delivered CI/CD-backed deployments and maintainable backend services with structured validation and testing.

## Education
{self.profile.education}
"""

    def _markdown_to_html(self, markdown_text: str) -> str:
        """Convert conservative Markdown into printable HTML."""
        lines = markdown_text.splitlines()
        body: list[str] = []
        in_list = False
        for line in lines:
            clean = line.strip()
            if not clean:
                if in_list:
                    body.append("</ul>")
                    in_list = False
                continue
            if clean.startswith("# "):
                if in_list:
                    body.append("</ul>")
                    in_list = False
                body.append(f"<h1>{html.escape(clean[2:])}</h1>")
            elif clean.startswith("## "):
                if in_list:
                    body.append("</ul>")
                    in_list = False
                body.append(f"<h2>{html.escape(clean[3:])}</h2>")
            elif clean.startswith("- "):
                if not in_list:
                    body.append("<ul>")
                    in_list = True
                body.append(f"<li>{html.escape(clean[2:])}</li>")
            else:
                if in_list:
                    body.append("</ul>")
                    in_list = False
                body.append(f"<p>{html.escape(clean)}</p>")
        if in_list:
            body.append("</ul>")
        return f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<style>
body {{ font-family: Arial, sans-serif; color: #161616; line-height: 1.32; font-size: 10.5pt; }}
h1 {{ font-size: 22pt; margin: 0 0 6px; color: #111; }}
h2 {{ font-size: 12pt; margin: 15px 0 5px; border-bottom: 1px solid #999; padding-bottom: 2px; }}
p {{ margin: 3px 0 7px; }}
ul {{ margin: 4px 0 8px 18px; padding: 0; }}
li {{ margin: 2px 0; }}
</style>
</head>
<body>
{chr(10).join(body)}
</body>
</html>"""

    def _write_basic_pdf(self, markdown_text: str, pdf_path: Path) -> None:
        """Write a simple valid text PDF without external renderers."""
        plain_lines = [line.replace("#", "").strip() for line in markdown_text.splitlines()]
        wrapped: list[str] = []
        for line in plain_lines:
            if not line:
                wrapped.append("")
                continue
            while len(line) > 92:
                split_at = line.rfind(" ", 0, 92)
                if split_at <= 0:
                    split_at = 92
                wrapped.append(line[:split_at])
                line = line[split_at:].strip()
            wrapped.append(line)

        content_lines = ["BT", "/F1 10 Tf", "50 790 Td", "14 TL"]
        for line in wrapped[:52]:
            safe = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            content_lines.append(f"({safe}) Tj")
            content_lines.append("T*")
        content_lines.append("ET")
        stream = "\n".join(content_lines).encode("latin-1", errors="replace")
        objects = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
            b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream",
        ]
        output = bytearray(b"%PDF-1.4\n")
        offsets: list[int] = [0]
        for index, obj in enumerate(objects, start=1):
            offsets.append(len(output))
            output.extend(f"{index} 0 obj\n".encode("ascii"))
            output.extend(obj)
            output.extend(b"\nendobj\n")
        xref_offset = len(output)
        output.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
        output.extend(b"0000000000 65535 f \n")
        for offset in offsets[1:]:
            output.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
        output.extend(
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii")
        )
        pdf_path.write_bytes(bytes(output))

    def _slug(self, value: str) -> str:
        """Create a filesystem-safe slug."""
        slug = "".join(char.lower() if char.isalnum() else "_" for char in value)
        return "_".join(part for part in slug.split("_") if part)[:120]


__all__ = ["ResumeTailor", "TailoredResume"]
