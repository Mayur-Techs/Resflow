# Resflow Advanced Audit Findings

## Research Findings
- Public Fable/Mythos references found during web search describe frontier-model/agentic-OS patterns and safety concerns, not an installable magic model upgrade.
- The useful safe patterns are persistent planning, adaptive reasoning depth, independent verification, orchestration discipline, and self-review.
- `planning-with-files` documents persistent `task_plan.md`, `findings.md`, and `progress.md` files and a 2-action rule for saving discoveries.

## Installed Capabilities
- Project skill: `planning-with-files` installed at `.codex/skills/planning-with-files`.
- Global skills created and validated: `self-review-loop`, `code-reviewer`, `adaptive-thinking`, `verification-security-loop`, `mission-orchestrator`, `minimal-code-ladder`.

## Technical Decisions
- Do not install or emulate hacking/destructive capabilities.
- Implement safe "Mythos-style" behavior as planning, verification, review, browser-safe execution, and minimal-code constraints.
- Continue using dry-run and safe-mode gates for any job application automation.

## Audit Findings
- `run_config_from_payload()` used `bool(value)`, which treats string `"false"` as true if clients send form-style strings.
- Dashboard resume tailoring accepted arbitrary joined paths; local dashboard should only resolve resumes inside the project root.
- Dry-run records reused deterministic `https://example.com/jobs/{index}` URLs, causing repeated dry runs to collide on `url_hash`.
- Readiness had one coarse `live_ready` value and did not clearly separate apply readiness, Sheets readiness, and inbox readiness.
- Generated resumes and failed temp clone folders should be ignored by git.
- Cloud deployment needed explicit `HOST`/`PORT`, `/healthz`, environment-variable readiness, and a guard that blocks live browser automation in hosted mode.

## Fixes Applied
- Added typed boolean and integer parsing for dashboard payloads.
- Added root-contained resume resolution for live and tailoring paths.
- Added run-specific dry-run URLs.
- Added separate readiness flags for apply automation, Sheets tracking, and inbox monitoring.
- Updated dashboard UI to show readiness lanes.
- Updated `.gitignore` for generated files, caches, local secrets, logs, and temporary agent folders.
- Added cloud-safe mode, health checks, Render blueprint, runtime pin, README, cloud deployment guide, and API smoke test.

## Remaining Live Blockers
- `.env` is not present.
- API keys and LinkedIn credentials are not configured.
- Google service credentials and Gmail OAuth token are not present.
- Live browser applying should be tested locally only after dry-run validation succeeds.
- Free cloud deployment should run dashboard/dry-run flows only; visible browser applying remains a local-runner responsibility.
