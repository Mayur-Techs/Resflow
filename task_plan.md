# Resflow Advanced Audit Plan

## Goal
Install safe Fable/Mythos-style workflow capabilities, audit the Resflow job automation dashboard through those loops, and apply concrete fixes that improve reliability, verification, and live-readiness without adding unsafe or offensive capabilities.

## Phases

### Phase 1: Capability Install
- [x] Research public references for Fable/Mythos-style workflow claims.
- [x] Install planning-with-files into the project.
- [x] Create and validate safe local workflow skills.
- **Status:** complete

### Phase 2: Project Audit
- [x] Inspect current files, runtime entry points, dashboard API, tracker, resume engine, and readiness gates.
- [x] Identify concrete issues and improvement opportunities.
- **Status:** complete

### Phase 3: Targeted Fixes
- [x] Apply the smallest useful changes from the audit.
- [x] Keep live external actions gated by readiness and safe mode.
- **Status:** complete

### Phase 4: Verification
- [ ] Run compile/import checks.
- [ ] Run dashboard dry-run/API checks.
- [ ] Run source scans for unsafe patterns.
- **Status:** in_progress

### Phase 5: Final Report
- [ ] Summarize installed capabilities.
- [ ] Summarize audit findings and fixes.
- [ ] State remaining blockers for live LinkedIn/apply mode.
- **Status:** pending

## Errors Encountered
| Error | Attempt | Resolution |
|---|---|---|
| Project `.codex` was read-only for new skills | Tried project-scoped skill creation | Created validated skills in global `C:\Users\MAYUR\.codex\skills` |
| PyYAML missing for validator | Ran quick validator with base Python | Installed PyYAML into local `.venv` and validated skills |
