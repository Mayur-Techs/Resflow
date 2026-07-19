"""Readiness check for running AutoApply locally."""

from __future__ import annotations

from pathlib import Path


REQUIRED_ENV_KEYS = [
    "GROQ_API_KEY",
    "DISCORD_WEBHOOK_URL",
    "GOOGLE_SHEETS_ID",
    "LINKEDIN_EMAIL",
    "LINKEDIN_PASSWORD",
]


def read_env(path: Path) -> dict[str, str]:
    """Read simple KEY=VALUE lines from a .env file."""
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        clean = line.strip()
        if not clean or clean.startswith("#") or "=" not in clean:
            continue
        key, value = clean.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def status(label: str, ok: bool, detail: str) -> None:
    """Print one readiness status line."""
    mark = "OK" if ok else "MISSING"
    print(f"[{mark}] {label}: {detail}")


def main() -> None:
    """Run local readiness checks."""
    root = Path.cwd()
    env_values = read_env(root / ".env")
    google_credentials = root / "credentials" / "google_credentials.json"
    gmail_token = root / "credentials" / "gmail_oauth_token.json"
    resume = root / "data" / "resume.pdf"
    profile = root / "data" / "profile.json"
    venv = root / ".venv" / "Scripts" / "python.exe"
    status(".env", bool(env_values), str(root / ".env"))
    for key in REQUIRED_ENV_KEYS:
        value = env_values.get(key, "")
        status(key, bool(value) and "your_" not in value and value != "x", "configured" if value else "not set")

    status("profile", profile.exists(), "data/profile.json")
    status("resume", resume.exists(), "data/resume.pdf")
    status("google credentials", google_credentials.exists(), "credentials/google_credentials.json")
    status("gmail token", gmail_token.exists(), "credentials/gmail_oauth_token.json")
    status("venv", venv.exists(), ".venv/Scripts/python.exe")
    status("dashboard", (root / "dashboard_app.py").exists() and (root / "dashboard" / "static" / "index.html").exists(), "run_dashboard.bat")

    apply_ready = all(
        [
            bool(env_values.get("GROQ_API_KEY")),
            bool(env_values.get("DISCORD_WEBHOOK_URL")),
            bool(env_values.get("LINKEDIN_EMAIL")),
            bool(env_values.get("LINKEDIN_PASSWORD")),
            profile.exists(),
            resume.exists(),
            venv.exists(),
        ]
    )
    sheets_ready = bool(env_values.get("GOOGLE_SHEETS_ID")) and google_credentials.exists()
    inbox_ready = google_credentials.exists() and gmail_token.exists()
    print("\nReadiness summary:")
    status("apply automation", apply_ready, "Groq + Discord + LinkedIn + profile + resume")
    status("sheets tracking", sheets_ready, "Google Sheets ID + google_credentials.json")
    status("inbox monitoring", inbox_ready, "google_credentials.json + gmail_oauth_token.json")

    resumes = sorted(path.name for path in root.glob("*.pdf"))
    generated = sorted(path.name for path in (root / "data" / "generated_resumes").glob("*.pdf")) if (root / "data" / "generated_resumes").exists() else []
    print("\nAvailable root resumes:")
    for resume in resumes:
        print(f"- {resume}")
    if generated:
        print("\nGenerated tailored resumes:")
        for resume in generated:
            print(f"- {resume}")


if __name__ == "__main__":
    main()
