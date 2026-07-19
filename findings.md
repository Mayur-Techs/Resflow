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
