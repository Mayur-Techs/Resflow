"""Dashboard-controlled automation run manager."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from playwright.async_api import async_playwright

from src.applier import JobApplier
from src.config import Settings
from src.evaluator import JobEvaluator
from src.models import ApplicationStatus, EvaluationResult, JobListing, UserProfile
from src.notifier import DiscordNotifier
from src.question_responder import QuestionResponder
from src.resume_engine import ResumeTailor
from src.scraper import LinkedInScraper
from src.tracker import ApplicationTracker

logger = logging.getLogger(__name__)
RunStatus = Literal["idle", "running", "stopping", "complete", "failed"]


@dataclass(slots=True)
class RunConfig:
    """Configuration submitted from the dashboard."""

    roles: list[str]
    locations: list[str]
    boards: list[str]
    max_applications: int
    duration_minutes: int
    min_match_score: int
    safe_mode: bool
    selected_resume: str
    tailor_resume: bool
    dry_run: bool
    job_description: str = ""


@dataclass(slots=True)
class RunState:
    """Current dashboard run state."""

    run_id: str = ""
    status: RunStatus = "idle"
    started_at: str = ""
    ended_at: str = ""
    applied: int = 0
    skipped: int = 0
    failed: int = 0
    discovered: int = 0
    last_error: str = ""
    config: RunConfig | None = None


class RunManager:
    """Coordinate dashboard-triggered discovery, evaluation, application, and logging."""

    def __init__(
        self,
        settings_factory: Callable[[], Settings],
        profile_factory: Callable[[], UserProfile],
        tracker_factory: Callable[[Settings], Awaitable[ApplicationTracker]],
        root: Path,
    ) -> None:
        """Initialize the run manager."""
        self.settings_factory = settings_factory
        self.profile_factory = profile_factory
        self.tracker_factory = tracker_factory
        self.root = root
        self.state = RunState()
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._logs: deque[str] = deque(maxlen=500)
        self._subscribers: set[asyncio.Queue[str]] = set()

    async def start(self, config: RunConfig) -> RunState:
        """Start a new automation run."""
        if self._task is not None and not self._task.done():
            raise RuntimeError("A run is already active")
        self._stop_event = asyncio.Event()
        self.state = RunState(
            run_id=str(uuid.uuid4()),
            status="running",
            started_at=datetime.now(timezone.utc).isoformat(),
            config=config,
        )
        self._task = asyncio.create_task(self._run(config, self.state.run_id))
        await self.log("Run started")
        return self.state

    async def stop(self) -> RunState:
        """Ask the active run to stop."""
        if self.state.status == "running":
            self.state.status = "stopping"
            self._stop_event.set()
            await self.log("Stop requested")
        return self.state

    async def subscribe(self) -> asyncio.Queue[str]:
        """Subscribe to live log events."""
        queue: asyncio.Queue[str] = asyncio.Queue()
        for line in self._logs:
            await queue.put(line)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[str]) -> None:
        """Remove a live log subscriber."""
        self._subscribers.discard(queue)

    async def log(self, message: str) -> None:
        """Record and broadcast a dashboard log message."""
        line = f"{datetime.now(timezone.utc).isoformat()} | {message}"
        self._logs.append(line)
        for queue in list(self._subscribers):
            await queue.put(line)

    def snapshot(self) -> dict[str, object]:
        """Return a JSON-ready run snapshot."""
        return {
            "run_id": self.state.run_id,
            "status": self.state.status,
            "started_at": self.state.started_at,
            "ended_at": self.state.ended_at,
            "applied": self.state.applied,
            "skipped": self.state.skipped,
            "failed": self.state.failed,
            "discovered": self.state.discovered,
            "last_error": self.state.last_error,
            "logs": list(self._logs)[-100:],
        }

    async def _run(self, config: RunConfig, run_id: str) -> None:
        """Run live or dry automation."""
        try:
            if config.dry_run:
                await self._run_dry(config, run_id)
            else:
                await self._run_live(config, run_id)
            if self.state.status == "stopping":
                self.state.status = "complete"
                await self.log("Run stopped cleanly")
            else:
                self.state.status = "complete"
                await self.log("Run complete")
        except Exception as exc:
            self.state.status = "failed"
            self.state.last_error = str(exc)
            logger.exception("Dashboard run failed")
            await self.log(f"Run failed: {exc}")
        finally:
            self.state.ended_at = datetime.now(timezone.utc).isoformat()

    async def _run_dry(self, config: RunConfig, run_id: str) -> None:
        """Run a deterministic dry test without opening LinkedIn."""
        profile = self.profile_factory()
        settings = self.settings_factory()
        tracker = await self.tracker_factory(settings)
        resume_tailor = ResumeTailor(profile, settings.GROQ_API_KEY)
        base_resume = self._resume_path(config.selected_resume)
        await self.log("Dry run mode: no browser actions will be submitted")
        for index, role in enumerate(config.roles[: max(1, config.max_applications)], start=1):
            if self._stop_event.is_set():
                return
            company = f"Demo Company {index}"
            description = config.job_description or f"{role} role requiring Python, APIs, automation, Playwright, and LLM integrations."
            job = JobListing(
                title=role,
                company=company,
                description=description,
                apply_url=f"https://example.com/jobs/{run_id}/{index}",
                source_board="DryRun",
            )
            self.state.discovered += 1
            await self.log(f"Discovered dry job: {job.title} at {job.company}")
            evaluation = EvaluationResult(
                job_id=job.id,
                match_score=92,
                reasoning="Dry-run deterministic match for dashboard verification.",
                ats_resume_summary="Dry-run ATS summary.",
            )
            if evaluation.match_score < config.min_match_score:
                self.state.skipped += 1
                await tracker.record_skip(job, evaluation.match_score)
                await self.log(f"Skipped dry job at score {evaluation.match_score}/100")
                continue
            resume_path = base_resume
            if config.tailor_resume:
                tailored = await resume_tailor.tailor(job.title, job.company, job.description, base_resume)
                resume_path = tailored.pdf_path
                await self.log(f"Generated tailored resume: {tailored.pdf_path.name}")
            await tracker.record_application(
                job_id=str(job.id),
                url_hash=job.url_hash,
                company=job.company,
                role=job.title,
                platform="DRY_RUN",
                match_score=evaluation.match_score,
                status=ApplicationStatus.APPLIED.value,
                applied_at=datetime.now(timezone.utc).isoformat(),
                failure_reason=None,
                apply_url=str(job.apply_url),
                resume_path=str(resume_path),
                resume_name=resume_path.name,
                run_id=run_id,
            )
            self.state.applied += 1
            await self.log(f"Recorded dry application with resume {resume_path.name}")
            await asyncio.sleep(0.2)

    async def _run_live(self, config: RunConfig, run_id: str) -> None:
        """Run real LinkedIn discovery and application automation."""
        settings = self.settings_factory()
        profile = self.profile_factory()
        tracker = await self.tracker_factory(settings)
        notifier = DiscordNotifier(settings.DISCORD_WEBHOOK_URL)
        responder = QuestionResponder(profile, settings.GROQ_API_KEY)
        evaluator = JobEvaluator(profile, settings.GROQ_API_KEY)
        resume_tailor = ResumeTailor(profile, settings.GROQ_API_KEY)
        base_resume = self._resume_path(config.selected_resume)
        applier = JobApplier(responder, base_resume, config.safe_mode)
        scraper = LinkedInScraper(
            email=settings.LINKEDIN_EMAIL,
            password=settings.LINKEDIN_PASSWORD,
            target_roles=config.roles,
            target_locations=config.locations,
            tracker=tracker,
            daily_limit=config.max_applications,
        )
        deadline = datetime.now(timezone.utc) + timedelta(minutes=config.duration_minutes)
        await notifier.notify("APPLIED", "System", "Dashboard Run", extra=f"Run {run_id} started")

        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=False, slow_mo=50)
            context = await browser.new_context()
            page = await context.new_page()
            try:
                async for job in scraper.discover_with_page(page):
                    if self._stop_event.is_set() or datetime.now(timezone.utc) >= deadline:
                        break
                    if self.state.applied >= config.max_applications:
                        break
                    self.state.discovered += 1
                    await self.log(f"Discovered: {job.title} at {job.company}")
                    try:
                        evaluation = await evaluator.evaluate(job.id, job.title, job.company, job.description)
                        if evaluation.match_score < config.min_match_score:
                            self.state.skipped += 1
                            await tracker.record_skip(job, evaluation.match_score)
                            await self.log(f"Skipped {job.company}: {evaluation.match_score}/100")
                            continue
                        resume_path = base_resume
                        if config.tailor_resume:
                            tailored = await resume_tailor.tailor(job.title, job.company, job.description, base_resume)
                            resume_path = tailored.pdf_path
                            await self.log(f"Tailored resume generated: {tailored.pdf_path.name}")
                        result = await applier.apply(job, page, resume_path=resume_path)
                        await tracker.record_application(
                            job_id=str(job.id),
                            url_hash=job.url_hash,
                            company=job.company,
                            role=job.title,
                            platform=result.form_platform.value,
                            match_score=evaluation.match_score,
                            status=result.status.value,
                            applied_at=result.applied_at.isoformat() if result.applied_at else None,
                            failure_reason=result.failure_reason,
                            apply_url=str(job.apply_url),
                            resume_path=str(resume_path),
                            resume_name=resume_path.name,
                            run_id=run_id,
                        )
                        await notifier.notify(result.status.value, job.company, job.title, evaluation.match_score, str(job.apply_url))
                        if result.status == ApplicationStatus.APPLIED:
                            self.state.applied += 1
                        else:
                            self.state.failed += 1
                        await self.log(f"{result.status.value}: {job.title} at {job.company}")
                    except Exception as exc:
                        self.state.failed += 1
                        self.state.last_error = str(exc)
                        await self.log(f"Failed processing {job.company}: {exc}")
                        continue
            finally:
                await browser.close()

    def _resume_path(self, selected_resume: str) -> Path:
        """Resolve a selected resume name to a safe local path."""
        candidate = Path(selected_resume)
        root_resolved = self.root.resolve()
        if candidate.is_absolute():
            try:
                resolved_candidate = candidate.resolve()
            except OSError:
                resolved_candidate = candidate
            if resolved_candidate.exists() and root_resolved in resolved_candidate.parents:
                return resolved_candidate
        for directory in [self.root, self.root / "data", self.root / "data" / "generated_resumes"]:
            path = directory / selected_resume
            try:
                resolved_path = path.resolve()
            except OSError:
                continue
            if resolved_path.exists() and root_resolved in resolved_path.parents:
                return resolved_path
        default_path = self.root / "data" / "resume.pdf"
        if default_path.exists():
            return default_path
        raise FileNotFoundError("No usable resume PDF found")


def run_config_from_payload(payload: dict[str, object]) -> RunConfig:
    """Parse dashboard JSON into a run config."""
    roles = _string_list(payload.get("roles")) or ["Python Developer"]
    locations = _string_list(payload.get("locations")) or ["Remote"]
    boards = _string_list(payload.get("boards")) or ["LinkedIn"]
    return RunConfig(
        roles=roles,
        locations=locations,
        boards=boards,
        max_applications=_int_range(payload.get("max_applications"), default=5, minimum=1, maximum=30),
        duration_minutes=_int_range(payload.get("duration_minutes"), default=60, minimum=1, maximum=480),
        min_match_score=_int_range(payload.get("min_match_score"), default=80, minimum=0, maximum=100),
        safe_mode=_bool(payload.get("safe_mode"), default=True),
        selected_resume=str(payload.get("selected_resume", "resume.pdf")),
        tailor_resume=_bool(payload.get("tailor_resume"), default=True),
        dry_run=_bool(payload.get("dry_run"), default=True),
        job_description=str(payload.get("job_description", "")),
    )


def _string_list(value: object) -> list[str]:
    """Convert strings or arrays into a clean string list."""
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        return [part.strip() for part in value.replace("\n", ",").split(",") if part.strip()]
    return []


def _int_range(value: object, default: int, minimum: int, maximum: int) -> int:
    """Parse an integer and clamp it to an allowed range."""
    try:
        parsed = int(str(value)) if value is not None else default
    except (TypeError, ValueError):
        parsed = default
    return max(minimum, min(maximum, parsed))


def _bool(value: object, default: bool) -> bool:
    """Parse booleans from JSON or form-style values."""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
    return default


def encode_event(data: dict[str, object] | str) -> str:
    """Encode an SSE data event."""
    if isinstance(data, str):
        return f"data: {data}\n\n"
    return f"data: {json.dumps(data)}\n\n"


__all__ = ["RunConfig", "RunManager", "RunState", "encode_event", "run_config_from_payload"]
