# Cloud Deployment

Resflow can run as a cloud-hosted dashboard, but live browser automation should stay local unless you move to a dedicated paid browser worker or desktop/VPS environment. Free cloud services are good for the control panel, dry runs, resume tailoring, status pages, and Google Sheets-backed records.

## Recommended Free Architecture

```text
Render Web Service
  Resflow dashboard + API
  CLOUD_MODE=True
  SAFE_MODE=True
  /healthz health check

Google Sheets
  Durable application tracking

Local Windows machine
  Live Chrome automation
  CLOUD_MODE=False
  LinkedIn login/session
```

## Render

Use Render for the dashboard backend because it supports Python web services and can run this aiohttp app directly.

Render settings:

- Build command: `pip install -r requirements.txt`
- Start command: `python dashboard_app.py`
- Health check path: `/healthz`
- Plan: free
- Environment variables: set from `.env.example`
- Required cloud override: `CLOUD_MODE=True`
- Recommended safety override: `SAFE_MODE=True`

Render free services may spin down after idle time and the local filesystem is ephemeral. Store durable application data in Google Sheets, not only in local SQLite, when hosted.

Official references:

- [Render free instance types](https://render.com/docs/free)
- [Render web services](https://render.com/docs/web-services)
- [Render environment variables and secret files](https://render-web.app.render.com/docs/environment-variables)

## Vercel and Netlify

Vercel and Netlify are good for static frontends and short serverless APIs. They are not the right free target for a long-running browser automation worker that needs visible Chrome, logged-in sessions, downloads, and live human checkpoints. If you use them, use them only as a frontend shell or thin API layer and keep Resflow's automation worker local or on Render/VPS.

Official references:

- [Vercel function timeout guidance](https://vercel.com/docs/errors/function_invocation_timeout)
- [Vercel Python Flask example](https://vercel.com/templates/python/flask-hello-world)
- [Netlify Functions API](https://docs.netlify.com/build/functions/api/)

## Deploy With Render Blueprint

1. Push this repository to GitHub.
2. In Render, choose `New` then `Blueprint`.
3. Connect the repository.
4. Confirm the service from `render.yaml`.
5. Add environment variables from `.env.example`.
6. Add Google credential files using Render secret files or move the credential JSON contents into a secure secret workflow.
7. Deploy.

After deploy, open:

```text
https://your-render-service.onrender.com/healthz
https://your-render-service.onrender.com/
```

## Live Applying

For real job applications, run locally:

```powershell
cd C:\Users\MAYUR\Documents\Resflow
.\.venv\Scripts\python.exe check_ready.py
.\.venv\Scripts\python.exe dashboard_app.py
```

Then open `http://127.0.0.1:8765`, verify readiness, keep `SAFE_MODE=True`, and disable `Dry run` only for a controlled test.
