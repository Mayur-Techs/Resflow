# Resflow

Resflow is a local-first job automation dashboard for searching roles, scoring matches, tailoring resumes, recording applications, and safely controlling browser-based apply flows. The dashboard is built as a SaaS-style control panel, but real browser applying is intentionally gated so you can dry-run, verify, and then run live actions from your own machine.

## What It Does

- Dashboard controls for roles, locations, boards, run duration, match score, resume selection, safe mode, dry-run mode, and resume tailoring.
- Live logs for discovery, resume generation, skips, failures, and application records.
- ATS-style resume tailoring from a selected resume and job description.
- SQLite application tracking with company, role, score, status, timestamp, resume name, resume path, apply URL, and run ID.
- Google Sheets-ready tracking when credentials and `GOOGLE_SHEETS_ID` are configured.
- LinkedIn browser automation path for local live runs.
- Cloud-safe mode for hosted dashboards where live browser automation is blocked by default.

## Safety Model

Use dry-run mode first. Resflow can open a real browser and interact with job sites only when `SAFE_MODE=True`, all readiness checks pass, and cloud mode is disabled. It does not bypass captchas, paywalls, access controls, or platform restrictions. If a site asks for manual verification or a question cannot be answered confidently, treat that as a human checkpoint.

## Local Setup

Run these commands from the project folder:

```powershell
cd C:\Users\MAYUR\Documents\Resflow
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\pip.exe install -r requirements.txt
.\.venv\Scripts\playwright.exe install chromium
Copy-Item .env.example .env
```

Then edit `.env` with your real keys and accounts.

Required for full live mode:

- `GROQ_API_KEY`
- `DISCORD_WEBHOOK_URL`
- `GOOGLE_SHEETS_ID`
- `LINKEDIN_EMAIL`
- `LINKEDIN_PASSWORD`
- `credentials/google_credentials.json`
- `credentials/gmail_oauth_token.json` for inbox monitoring
- `data/profile.json`
- `data/resume.pdf`

## Run Locally

Check readiness:

```powershell
.\.venv\Scripts\python.exe check_ready.py
```

Start the dashboard:

```powershell
.\.venv\Scripts\python.exe dashboard_app.py
```

Open:

```text
http://127.0.0.1:8765
```

Fast Windows shortcuts:

```powershell
.\check_ready.bat
.\run_dashboard.bat
```

## Recommended Run Flow

1. Keep `Dry run` enabled and click `Start Run`.
2. Confirm the logs, generated resume, and application table look right.
3. Use `Tailor Resume` with a real job description and inspect the generated resume in `data/generated_resumes/`.
4. Add real `.env` values and credentials.
5. Run `check_ready.py`.
6. Disable `Dry run` only when the dashboard says live setup is ready.

## Cloud Deployment

The best free cloud split is:

- Render: host the Resflow dashboard/backend in `CLOUD_MODE=True`.
- Google Sheets: durable tracking outside the ephemeral cloud filesystem.
- Local machine: run live Chrome/LinkedIn applying with `CLOUD_MODE=False`.

Deploying this dashboard to Render is supported by `render.yaml`. Free cloud should be used for the dashboard, dry runs, ATS generation, status checks, and reviewing tracked data. Real visible Chrome automation should run locally because free serverless/cloud hosts are not designed for long interactive browser sessions.

See [CLOUD_DEPLOYMENT.md](CLOUD_DEPLOYMENT.md) for the deployment steps and platform tradeoffs.

## Smoke Test

```powershell
.\.venv\Scripts\python.exe scripts\smoke_dashboard.py
```

This starts the aiohttp app in-process, checks `/healthz` and `/api/status`, verifies cloud-mode live blocking, and runs a one-application dry run.

