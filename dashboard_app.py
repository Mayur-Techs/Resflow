"""Local SaaS-style dashboard for AutoApply Engine."""

from __future__ import annotations

import json
import os
from pathlib import Path

from aiohttp import web

from src.config import Settings, get_settings
from src.models import UserProfile
from src.resume_engine import ResumeTailor
from src.run_manager import RunManager, encode_event, run_config_from_payload
from src.tracker import ApplicationTracker

ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "dashboard" / "static"
REQUIRED_ENV_KEYS = ["GROQ_API_KEY", "DISCORD_WEBHOOK_URL", "GOOGLE_SHEETS_ID", "LINKEDIN_EMAIL", "LINKEDIN_PASSWORD"]
OPTIONAL_ENV_KEYS = [
    "SAFE_MODE",
    "MAX_APPLICATIONS_PER_DAY",
    "MIN_MATCH_SCORE",
    "PROFILE_PATH",
    "RESUME_PATH",
    "DB_PATH",
    "GMAIL_OAUTH_CREDENTIALS_PATH",
    "GMAIL_TOKEN_PATH",
]
CONFIG_CHECK_NAME = ".env / environment"
CLOUD_MODE = os.getenv("CLOUD_MODE", "").strip().lower() in {"1", "true", "yes", "on"} or os.getenv("RENDER", "").strip().lower() == "true"


def read_env() -> dict[str, str]:
    """Read .env and process environment values without exposing secrets."""
    env_path = ROOT / ".env"
    values: dict[str, str] = {}
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            clean = line.strip()
            if not clean or clean.startswith("#") or "=" not in clean:
                continue
            key, value = clean.split("=", 1)
            values[key.strip()] = value.strip()
    for key in REQUIRED_ENV_KEYS + OPTIONAL_ENV_KEYS:
        if key in os.environ:
            values[key] = os.environ[key]
    return values


def readiness() -> dict[str, object]:
    """Return dashboard readiness state."""
    env = read_env()
    checks: list[dict[str, object]] = []
    config_detail = "process env" if env and not (ROOT / ".env").exists() else str(ROOT / ".env")
    checks.append({"name": CONFIG_CHECK_NAME, "ok": bool(env), "detail": config_detail})
    for key in REQUIRED_ENV_KEYS:
        value = env.get(key, "")
        checks.append({"name": key, "ok": bool(value) and "your_" not in value and value != "x", "detail": "configured" if value else "missing"})
    checks.append({"name": "Profile", "ok": (ROOT / "data" / "profile.json").exists(), "detail": "data/profile.json"})
    checks.append({"name": "Resume", "ok": (ROOT / "data" / "resume.pdf").exists(), "detail": "data/resume.pdf"})
    google_credentials_ok = (ROOT / "credentials" / "google_credentials.json").exists()
    gmail_token_ok = (ROOT / "credentials" / "gmail_oauth_token.json").exists()
    checks.append({"name": "Google credentials", "ok": google_credentials_ok, "detail": "credentials/google_credentials.json"})
    checks.append({"name": "Gmail token", "ok": gmail_token_ok, "detail": "credentials/gmail_oauth_token.json"})
    runtime_detail = "cloud runtime" if CLOUD_MODE else ".venv/Scripts/python.exe"
    checks.append({"name": "Python runtime", "ok": CLOUD_MODE or (ROOT / ".venv" / "Scripts" / "python.exe").exists(), "detail": runtime_detail})
    apply_ready = all(bool(check["ok"]) for check in checks if check["name"] in [CONFIG_CHECK_NAME, "GROQ_API_KEY", "DISCORD_WEBHOOK_URL", "LINKEDIN_EMAIL", "LINKEDIN_PASSWORD", "Profile", "Resume", "Python runtime"])
    sheets_ready = bool(env.get("GOOGLE_SHEETS_ID")) and google_credentials_ok
    inbox_ready = google_credentials_ok and gmail_token_ok
    live_ready = apply_ready and sheets_ready and not CLOUD_MODE
    return {
        "checks": checks,
        "live_ready": live_ready,
        "apply_ready": apply_ready,
        "sheets_ready": sheets_ready,
        "inbox_ready": inbox_ready,
        "cloud_mode": CLOUD_MODE,
        "env_present": bool(env),
    }


def settings_or_demo() -> Settings:
    """Load real settings or safe demo settings for dry-run/dashboard mode."""
    try:
        return get_settings()
    except Exception:
        return Settings(
            GROQ_API_KEY="dry-run",
            DISCORD_WEBHOOK_URL="",
            GOOGLE_SHEETS_ID="",
            LINKEDIN_EMAIL="dry@example.com",
            LINKEDIN_PASSWORD="dry-run",
        )


def profile_or_demo() -> UserProfile:
    """Load the real profile."""
    data = json.loads((ROOT / "data" / "profile.json").read_text(encoding="utf-8"))
    resume_path = ROOT / str(data.get("resume_path", "data/resume.pdf"))
    if not resume_path.exists():
        data["resume_path"] = str(ensure_demo_resume().relative_to(ROOT))
    return UserProfile.model_validate(data)


def ensure_demo_resume() -> Path:
    """Create a tiny demo resume PDF for dry-run/cloud dashboard mode."""
    path = ROOT / "data" / "demo_resume.pdf"
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = b"BT\n/F1 12 Tf\n50 780 Td\n(Demo resume placeholder for dry-run mode only.) Tj\nET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n" + stream + b"\nendstream",
    ]
    output = bytearray(b"%PDF-1.4\n")
    offsets = [0]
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
    output.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii"))
    path.write_bytes(bytes(output))
    return path


async def tracker_for(settings: Settings) -> ApplicationTracker:
    """Create and initialize a tracker."""
    tracker = ApplicationTracker(
        db_path=str(settings.DB_PATH),
        sheets_id=settings.GOOGLE_SHEETS_ID,
        credentials_path=str(settings.GMAIL_OAUTH_CREDENTIALS_PATH),
    )
    await tracker.initialize()
    return tracker


def list_resumes() -> list[dict[str, object]]:
    """Return all available PDF resumes."""
    resumes: list[dict[str, object]] = []
    for directory in [ROOT, ROOT / "data", ROOT / "data" / "generated_resumes"]:
        if not directory.exists():
            continue
        for path in sorted(directory.glob("*.pdf")):
            resumes.append({"name": path.name, "path": str(path.relative_to(ROOT)), "bytes": path.stat().st_size})
    return resumes


def resolve_resume_path(selected_resume: str) -> Path:
    """Resolve a dashboard-selected resume under the project root."""
    raw = selected_resume.strip()
    candidates = [ROOT / raw, ROOT / "data" / raw, ROOT / "data" / "generated_resumes" / raw]
    root_resolved = ROOT.resolve()
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        if resolved.exists() and root_resolved in resolved.parents:
            return resolved
    default_path = (ROOT / "data" / "resume.pdf").resolve()
    if default_path.exists():
        return default_path
    raise web.HTTPBadRequest(text="Selected resume was not found inside the project.")


def create_app() -> web.Application:
    """Create the local dashboard app."""
    app = web.Application()
    manager = RunManager(settings_or_demo, profile_or_demo, tracker_for, ROOT)
    app["manager"] = manager

    async def index(_: web.Request) -> web.FileResponse:
        return web.FileResponse(STATIC_DIR / "index.html")

    async def health(_: web.Request) -> web.Response:
        return web.json_response({"ok": True, "cloud_mode": CLOUD_MODE})

    async def api_status(_: web.Request) -> web.Response:
        state = readiness()
        state["resumes"] = list_resumes()
        state["run"] = manager.snapshot()
        profile = profile_or_demo()
        state["profile"] = {
            "full_name": profile.full_name,
            "current_role": profile.current_role,
            "target_roles": profile.target_roles,
            "target_locations": profile.target_locations,
            "min_match_score": profile.min_match_score,
        }
        return web.json_response(state)

    async def api_applications(_: web.Request) -> web.Response:
        settings = settings_or_demo()
        tracker = await tracker_for(settings)
        records = await tracker.list_applications(limit=200)
        return web.json_response({"records": records})

    async def api_start(request: web.Request) -> web.Response:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise web.HTTPBadRequest(text="JSON object required")
        config = run_config_from_payload(payload)
        if not config.dry_run and CLOUD_MODE:
            raise web.HTTPBadRequest(text="Live browser automation is disabled in cloud mode. Run live applying from your local machine.")
        ready = readiness()
        if not config.dry_run and not bool(ready["live_ready"]):
            raise web.HTTPBadRequest(text="Live run is not ready. Complete .env and required files first.")
        state = await manager.start(config)
        return web.json_response(manager.snapshot() | {"run_id": state.run_id})

    async def api_stop(_: web.Request) -> web.Response:
        await manager.stop()
        return web.json_response(manager.snapshot())

    async def api_tailor(request: web.Request) -> web.Response:
        payload = await request.json()
        if not isinstance(payload, dict):
            raise web.HTTPBadRequest(text="JSON object required")
        profile = profile_or_demo()
        settings = settings_or_demo()
        selected_resume = str(payload.get("selected_resume", "resume.pdf"))
        role = str(payload.get("role", "Target Role"))
        company = str(payload.get("company", "Target Company"))
        description = str(payload.get("job_description", ""))
        base_resume = resolve_resume_path(selected_resume)
        tailored = await ResumeTailor(profile, settings.GROQ_API_KEY).tailor(role, company, description, base_resume)
        return web.json_response({"markdown_path": str(tailored.markdown_path), "pdf_path": str(tailored.pdf_path), "name": tailored.pdf_path.name})

    async def api_run(_: web.Request) -> web.Response:
        return web.json_response(manager.snapshot())

    async def events(_: web.Request) -> web.StreamResponse:
        response = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache", "Connection": "keep-alive"})
        await response.prepare(_)
        queue = await manager.subscribe()
        try:
            await response.write(encode_event(manager.snapshot()).encode("utf-8"))
            while True:
                line = await queue.get()
                await response.write(encode_event(line).encode("utf-8"))
        finally:
            manager.unsubscribe(queue)
        return response

    app.router.add_get("/", index)
    app.router.add_get("/healthz", health)
    app.router.add_get("/api/status", api_status)
    app.router.add_get("/api/applications", api_applications)
    app.router.add_get("/api/run", api_run)
    app.router.add_post("/api/run/start", api_start)
    app.router.add_post("/api/run/stop", api_stop)
    app.router.add_post("/api/resume/tailor", api_tailor)
    app.router.add_get("/events", events)
    app.router.add_static("/static", STATIC_DIR)
    return app


def main() -> None:
    """Run the local dashboard server."""
    port = int(os.getenv("PORT", "8765"))
    host = os.getenv("HOST", "0.0.0.0" if CLOUD_MODE or os.getenv("PORT") else "127.0.0.1")
    web.run_app(create_app(), host=host, port=port)


if __name__ == "__main__":
    main()
