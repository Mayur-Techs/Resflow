"""SQLite and Google Sheets tracking for applications."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TypedDict

import aiosqlite
import gspread
from tenacity import retry, stop_after_attempt, wait_exponential

from src.models import ApplicationStatus, JobListing

logger = logging.getLogger(__name__)


class ApplicationRecord(TypedDict):
    """Application record returned from the tracker."""

    id: str
    url_hash: str
    company: str
    role: str
    platform: str
    match_score: int
    status: str
    applied_at: str | None
    day3_sent: int
    day5_sent: int
    response: str
    apply_url: str
    resume_path: str
    resume_name: str
    run_id: str


class ApplicationTracker:
    """Persist applications locally and mirror records to Google Sheets."""

    def __init__(self, db_path: str, sheets_id: str, credentials_path: str) -> None:
        """Initialize tracker configuration."""
        self.db_path = Path(db_path)
        self.sheets_id = sheets_id
        self.credentials_path = Path(credentials_path)

    async def _connect(self) -> aiosqlite.Connection:
        """Open a SQLite connection and enable WAL mode."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        connection = await aiosqlite.connect(self.db_path)
        connection.row_factory = aiosqlite.Row
        await connection.execute("PRAGMA journal_mode=WAL")
        await connection.commit()
        return connection

    async def initialize(self) -> None:
        """Create the application table if it does not exist."""
        connection = await self._connect()
        try:
            await connection.execute(
                """
                CREATE TABLE IF NOT EXISTS applications (
                    id TEXT PRIMARY KEY,
                    url_hash TEXT NOT NULL UNIQUE,
                    company TEXT NOT NULL,
                    role TEXT NOT NULL,
                    platform TEXT NOT NULL,
                    match_score INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    applied_at TEXT,
                    day3_sent INTEGER NOT NULL DEFAULT 0,
                    day5_sent INTEGER NOT NULL DEFAULT 0,
                    response TEXT NOT NULL DEFAULT '',
                    failure_reason TEXT,
                    apply_url TEXT NOT NULL,
                    resume_path TEXT NOT NULL DEFAULT '',
                    resume_name TEXT NOT NULL DEFAULT '',
                    run_id TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            await self._ensure_column(connection, "resume_path", "TEXT NOT NULL DEFAULT ''")
            await self._ensure_column(connection, "resume_name", "TEXT NOT NULL DEFAULT ''")
            await self._ensure_column(connection, "run_id", "TEXT NOT NULL DEFAULT ''")
            await connection.commit()
        finally:
            await connection.close()

    async def _ensure_column(self, connection: aiosqlite.Connection, name: str, definition: str) -> None:
        """Add a column when an older database does not have it."""
        cursor = await connection.execute("PRAGMA table_info(applications)")
        rows = await cursor.fetchall()
        existing = {str(row["name"]) for row in rows}
        if name not in existing:
            await connection.execute(f"ALTER TABLE applications ADD COLUMN {name} {definition}")

    async def is_duplicate(self, url_hash: str) -> bool:
        """Return whether the URL hash already exists."""
        connection = await self._connect()
        try:
            cursor = await connection.execute("SELECT COUNT(*) AS count FROM applications WHERE url_hash = ?", (url_hash,))
            row = await cursor.fetchone()
            return bool(row["count"] if row is not None else 0)
        finally:
            await connection.close()

    async def record_application(
        self,
        job_id: str,
        url_hash: str,
        company: str,
        role: str,
        platform: str,
        match_score: int,
        status: str,
        applied_at: str | None,
        failure_reason: str | None,
        apply_url: str,
        resume_path: str = "",
        resume_name: str = "",
        run_id: str = "",
    ) -> None:
        """Insert or update an application record and sync it to Sheets."""
        now = datetime.now(timezone.utc).isoformat()
        connection = await self._connect()
        try:
            await connection.execute(
                """
                INSERT INTO applications (
                    id, url_hash, company, role, platform, match_score, status,
                    applied_at, failure_reason, apply_url, resume_path, resume_name, run_id, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(url_hash) DO UPDATE SET
                    status = excluded.status,
                    match_score = excluded.match_score,
                    platform = excluded.platform,
                    applied_at = COALESCE(excluded.applied_at, applications.applied_at),
                    failure_reason = excluded.failure_reason,
                    resume_path = excluded.resume_path,
                    resume_name = excluded.resume_name,
                    run_id = excluded.run_id,
                    updated_at = excluded.updated_at
                """,
                (
                    job_id,
                    url_hash,
                    company,
                    role,
                    platform,
                    match_score,
                    status,
                    applied_at,
                    failure_reason,
                    apply_url,
                    resume_path,
                    resume_name,
                    run_id,
                    now,
                    now,
                ),
            )
            await connection.commit()
        finally:
            await connection.close()

        record: ApplicationRecord = {
            "id": job_id,
            "url_hash": url_hash,
            "company": company,
            "role": role,
            "platform": platform,
            "match_score": match_score,
            "status": status,
            "applied_at": applied_at,
            "day3_sent": 0,
            "day5_sent": 0,
            "response": "",
            "apply_url": apply_url,
            "resume_path": resume_path,
            "resume_name": resume_name,
            "run_id": run_id,
        }
        try:
            await asyncio.to_thread(self._sync_to_sheets, record)
        except Exception as exc:
            logger.warning("Google Sheets sync failed: %s", exc)

    async def record_skip(self, job: JobListing, match_score: int) -> None:
        """Record a skipped job."""
        await self.record_application(
            job_id=str(job.id),
            url_hash=job.url_hash,
            company=job.company,
            role=job.title,
            platform="UNKNOWN",
            match_score=match_score,
            status=ApplicationStatus.SKIPPED.value,
            applied_at=None,
            failure_reason=None,
            apply_url=str(job.apply_url),
        )

    async def list_applications(self, limit: int = 100) -> list[ApplicationRecord]:
        """Return recent application records for the dashboard."""
        connection = await self._connect()
        try:
            cursor = await connection.execute(
                """
                SELECT id, url_hash, company, role, platform, match_score, status,
                       applied_at, day3_sent, day5_sent, response, apply_url,
                       resume_path, resume_name, run_id
                FROM applications
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (limit,),
            )
            rows = await cursor.fetchall()
            return [self._row_to_record(row) for row in rows]
        finally:
            await connection.close()

    async def get_followup_due(self, days: int) -> list[ApplicationRecord]:
        """Return applications due for a day-N follow-up."""
        if days not in {3, 5}:
            raise ValueError("days must be 3 or 5")
        day_column = "day3_sent" if days == 3 else "day5_sent"
        target_date = (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()
        connection = await self._connect()
        try:
            cursor = await connection.execute(
                f"""
                SELECT id, url_hash, company, role, platform, match_score, status,
                       applied_at, day3_sent, day5_sent, response, apply_url,
                       resume_path, resume_name, run_id
                FROM applications
                WHERE status = ?
                  AND {day_column} = 0
                  AND applied_at IS NOT NULL
                  AND date(applied_at) = date(?)
                """,
                (ApplicationStatus.APPLIED.value, target_date),
            )
            rows = await cursor.fetchall()
            return [self._row_to_record(row) for row in rows]
        finally:
            await connection.close()

    async def mark_followup_sent(self, job_id: str, days: int) -> None:
        """Mark a day-3 or day-5 follow-up as sent."""
        if days not in {3, 5}:
            raise ValueError("days must be 3 or 5")
        day_column = "day3_sent" if days == 3 else "day5_sent"
        now = datetime.now(timezone.utc).isoformat()
        connection = await self._connect()
        try:
            await connection.execute(
                f"UPDATE applications SET {day_column} = 1, updated_at = ? WHERE id = ?",
                (now, job_id),
            )
            await connection.commit()
        finally:
            await connection.close()
        try:
            await asyncio.to_thread(self._mark_sheets_followup_sent, job_id, days)
        except Exception as exc:
            logger.warning("Google Sheets follow-up update failed: %s", exc)

    async def update_status(self, job_id: str, status: str) -> None:
        """Update application status and response text."""
        mapped_status = self._normalize_status(status)
        now = datetime.now(timezone.utc).isoformat()
        connection = await self._connect()
        try:
            await connection.execute(
                "UPDATE applications SET status = ?, response = ?, updated_at = ? WHERE id = ?",
                (mapped_status, status, now, job_id),
            )
            await connection.commit()
        finally:
            await connection.close()

    async def find_matching_application(self, sender_domain: str) -> ApplicationRecord | None:
        """Find the most recent application whose company appears in the sender domain."""
        normalized_domain = sender_domain.lower()
        connection = await self._connect()
        try:
            cursor = await connection.execute(
                """
                SELECT id, url_hash, company, role, platform, match_score, status,
                       applied_at, day3_sent, day5_sent, response, apply_url,
                       resume_path, resume_name, run_id
                FROM applications
                WHERE status = ?
                ORDER BY created_at DESC
                """,
                (ApplicationStatus.APPLIED.value,),
            )
            rows = await cursor.fetchall()
            for row in rows:
                record = self._row_to_record(row)
                company_token = "".join(ch for ch in record["company"].lower() if ch.isalnum())
                domain_token = "".join(ch for ch in normalized_domain if ch.isalnum())
                if company_token and company_token in domain_token:
                    return record
            return None
        finally:
            await connection.close()

    def _row_to_record(self, row: aiosqlite.Row) -> ApplicationRecord:
        """Convert a SQLite row to an application record."""
        return {
            "id": str(row["id"]),
            "url_hash": str(row["url_hash"]),
            "company": str(row["company"]),
            "role": str(row["role"]),
            "platform": str(row["platform"]),
            "match_score": int(row["match_score"]),
            "status": str(row["status"]),
            "applied_at": str(row["applied_at"]) if row["applied_at"] is not None else None,
            "day3_sent": int(row["day3_sent"]),
            "day5_sent": int(row["day5_sent"]),
            "response": str(row["response"]),
            "apply_url": str(row["apply_url"]),
            "resume_path": str(row["resume_path"]) if "resume_path" in row.keys() else "",
            "resume_name": str(row["resume_name"]) if "resume_name" in row.keys() else "",
            "run_id": str(row["run_id"]) if "run_id" in row.keys() else "",
        }

    def _normalize_status(self, status: str) -> str:
        """Map email classifications to application statuses."""
        normalized = status.upper()
        if normalized == "REJECTION":
            return "REJECTED"
        if normalized == "INTERVIEW_REQUEST":
            return "INTERVIEW"
        if normalized == "FOLLOW_UP":
            return "FOLLOW_UP"
        if normalized in {"REJECTED", "INTERVIEW", "FOLLOW_UP_SENT", "GHOST"}:
            return normalized
        if normalized in ApplicationStatus.__members__:
            return normalized
        return ApplicationStatus.APPLIED.value

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    def _sync_to_sheets(self, record: ApplicationRecord) -> None:
        """Append an application record to Google Sheets."""
        if not self.sheets_id or not self.credentials_path.exists():
            return
        client = gspread.service_account(filename=str(self.credentials_path))
        sheet = client.open_by_key(self.sheets_id).sheet1
        if not sheet.row_values(1):
            sheet.append_row(["Date", "Company", "Role", "Platform", "Score", "Status", "Day3", "Day5", "Response", "URL", "Resume", "RunID"])
        sheet.append_row(
            [
                record["applied_at"] or datetime.now(timezone.utc).isoformat(),
                record["company"],
                record["role"],
                record["platform"],
                record["match_score"],
                record["status"],
                "Sent" if record["day3_sent"] else "",
                "Sent" if record["day5_sent"] else "",
                record["response"],
                record["apply_url"],
                record["resume_name"],
                record["run_id"],
            ]
        )

    @retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
    def _mark_sheets_followup_sent(self, job_id: str, days: int) -> None:
        """Mark a follow-up column in Google Sheets when possible."""
        if not job_id or not self.sheets_id or not self.credentials_path.exists():
            return
        client = gspread.service_account(filename=str(self.credentials_path))
        sheet = client.open_by_key(self.sheets_id).sheet1
        records = sheet.get_all_records()
        target_column = 7 if days == 3 else 8
        for index, row in enumerate(records, start=2):
            row_url = str(row.get("URL", ""))
            if job_id in row_url:
                sheet.update_cell(index, target_column, "Sent")
                return


__all__ = ["ApplicationRecord", "ApplicationTracker"]
