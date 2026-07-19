"""Gmail inbox monitoring for application responses."""

from __future__ import annotations

import asyncio
import base64
import logging
import os
from datetime import datetime, timezone
from email import policy
from email.message import EmailMessage, Message
from email.parser import BytesParser
from email.utils import parseaddr
from pathlib import Path

import aioimaplib
import openai
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from src.models import EmailClassification
from src.notifier import DiscordNotifier
from src.prep_engine import InterviewPrepEngine
from src.tracker import ApplicationTracker

logger = logging.getLogger(__name__)


class InboxMonitor:
    """Monitor Gmail for replies to submitted applications."""

    def __init__(
        self,
        credentials_path: str,
        token_path: str,
        groq_api_key: str,
        tracker: ApplicationTracker,
        notifier: DiscordNotifier,
        prep_engine: InterviewPrepEngine,
        email_address: str | None = None,
    ) -> None:
        """Initialize the inbox monitor."""
        self.credentials_path = Path(credentials_path)
        self.token_path = Path(token_path)
        self.tracker = tracker
        self.notifier = notifier
        self.prep_engine = prep_engine
        self.email = email_address or os.getenv("LINKEDIN_EMAIL", "")
        self.client = openai.AsyncOpenAI(base_url="https://api.groq.com/openai/v1", api_key=groq_api_key)

    def _get_oauth_token(self) -> str:
        """Load, refresh, persist, and return a Gmail OAuth access token."""
        credentials = Credentials.from_authorized_user_file(str(self.token_path))
        if credentials.expired and credentials.refresh_token:
            credentials.refresh(Request())
            self.token_path.write_text(credentials.to_json(), encoding="utf-8")
        if not credentials.token:
            raise RuntimeError("Gmail OAuth token is missing")
        return credentials.token

    def _build_xoauth2_string(self, email_address: str, token: str) -> str:
        """Build a base64 XOAUTH2 authentication string."""
        raw = f"user={email_address}\x01auth=Bearer {token}\x01\x01"
        return base64.b64encode(raw.encode("utf-8")).decode("utf-8")

    @retry(stop=stop_after_attempt(5), wait=wait_exponential(multiplier=1, min=5, max=60))
    async def _connect(self) -> aioimaplib.IMAP4_SSL:
        """Connect and authenticate to Gmail over IMAP."""
        if not self.email:
            raise RuntimeError("Email address is required for Gmail IMAP login")
        client = aioimaplib.IMAP4_SSL("imap.gmail.com", 993)
        await client.wait_hello_from_server()
        token = self._get_oauth_token()
        xoauth = self._build_xoauth2_string(self.email, token)
        await client.authenticate("XOAUTH2", lambda _: xoauth.encode("utf-8"))
        await client.select("INBOX")
        return client

    async def _classify_email(self, subject: str, body: str) -> EmailClassification:
        """Classify an inbound email using Groq."""
        try:
            label = await self._classify_email_once(subject, body)
            return EmailClassification(label) if label in EmailClassification.__members__ else EmailClassification.UNKNOWN
        except Exception as exc:
            logger.warning("Email classification failed: %s", exc)
            return EmailClassification.UNKNOWN

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((openai.RateLimitError, openai.APIConnectionError)),
    )
    async def _classify_email_once(self, subject: str, body: str) -> str:
        """Call Groq once to classify an email."""
        response = await self.client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[
                {"role": "system", "content": "Classify this email. Return ONLY one word: INTERVIEW_REQUEST, REJECTION, FOLLOW_UP, or SPAM."},
                {"role": "user", "content": f"Subject: {subject}\n\nBody:\n{body[:500]}"},
            ],
            temperature=0,
            max_tokens=20,
        )
        return (response.choices[0].message.content or "").strip().upper()

    async def _process_email(self, raw_email: bytes) -> None:
        """Parse and process one raw email message."""
        message = BytesParser(policy=policy.default).parsebytes(raw_email)
        sender = self._sender(message)
        subject = str(message.get("subject", ""))
        body = self._body(message)
        sender_domain = sender.split("@")[-1].lower() if "@" in sender else ""
        matched = await self.tracker.find_matching_application(sender_domain)
        if matched is None:
            return

        classification = await self._classify_email(subject, body)
        await self.tracker.update_status(matched["id"], classification.value)
        event = self._notification_event(classification)
        await self.notifier.notify(event_type=event, company=matched["company"], role=matched["role"])
        if classification == EmailClassification.INTERVIEW_REQUEST:
            asyncio.create_task(self.prep_engine.generate_and_send(matched["role"], matched["company"], ""))

    async def monitor(self) -> None:
        """Continuously monitor Gmail for unseen messages."""
        while True:
            try:
                client = await self._connect()
                last_noop = datetime.now(timezone.utc)
                while True:
                    now = datetime.now(timezone.utc)
                    if (now - last_noop).total_seconds() > 900:
                        await client.noop()
                        last_noop = now

                    _, data = await client.uid("SEARCH", "UNSEEN")
                    uid_line = data[0] if data else b""
                    uids = uid_line.split() if isinstance(uid_line, bytes) else []
                    for uid in uids[-10:]:
                        _, msg_data = await client.uid("FETCH", uid, "(RFC822)")
                        raw_email = self._extract_raw_email(msg_data)
                        if raw_email:
                            await self._process_email(raw_email)
                            await client.uid("STORE", uid, "+FLAGS", "\\Seen")
                    await asyncio.sleep(30)
            except Exception as exc:
                logger.exception("Inbox monitor reconnecting after error: %s", exc)
                await asyncio.sleep(10)

    def _extract_raw_email(self, msg_data: list[bytes | tuple[bytes, bytes]]) -> bytes:
        """Extract RFC822 bytes from an aioimaplib FETCH response."""
        for item in msg_data:
            if isinstance(item, tuple) and len(item) == 2 and isinstance(item[1], bytes):
                return item[1]
            if isinstance(item, bytes) and b"Subject:" in item:
                return item
        return b""

    def _sender(self, message: Message) -> str:
        """Extract a normalized sender email address."""
        _, address = parseaddr(str(message.get("from", "")))
        return address.lower()

    def _body(self, message: Message) -> str:
        """Extract plain text from an email message."""
        if isinstance(message, EmailMessage):
            plain = message.get_body(preferencelist=("plain",))
            if plain is not None:
                content = plain.get_content()
                return str(content)
        if message.is_multipart():
            parts: list[str] = []
            for part in message.walk():
                if part.get_content_type() == "text/plain":
                    payload = part.get_payload(decode=True)
                    if isinstance(payload, bytes):
                        parts.append(payload.decode(part.get_content_charset() or "utf-8", errors="replace"))
            return "\n".join(parts)
        payload = message.get_payload(decode=True)
        if isinstance(payload, bytes):
            return payload.decode(message.get_content_charset() or "utf-8", errors="replace")
        return str(message.get_payload())

    def _notification_event(self, classification: EmailClassification) -> str:
        """Map email classifications to notification event names."""
        if classification == EmailClassification.INTERVIEW_REQUEST:
            return "INTERVIEW"
        if classification == EmailClassification.REJECTION:
            return "REJECTED"
        if classification == EmailClassification.FOLLOW_UP:
            return "FOLLOW_UP"
        return classification.value


__all__ = ["InboxMonitor"]
