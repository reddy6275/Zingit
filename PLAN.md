# PLAN.md — FINDINGIT ai Implementation Plan

## Architecture Overview
Single deployable Flask + Gunicorn application:
- `main.py` — WSGI entry point (`create_app()`)
- `app/config.py` — Environment configuration & Google Secret Manager / ADC integration
- `app/extensions.py` — Lazy/resilient Firebase Admin, Firestore, and Google GenAI clients
- `app/auth.py` — Firebase ID token verification decorator (`@require_auth`) & session helper
- `app/security.py` — Input sanitization, rate limiting, CSRF header checks, Pillow image validation & EXIF stripping
- `app/schemas.py` — Pydantic v2 models for reports, Vision output, Detective match evaluation, Verification answers, Recovery updates
- `app/agents/`
  - `vision_agent.py` — Agent 1: Multimodal Gemini image analysis + SHA-256 Firestore caching + strict unknown handling
  - `detective_agent.py` — Agent 2: Candidate shortlisting, bounded Gemini semantic comparison, deterministic fallback, weighted scoring (40/35/15/10 with missing-evidence normalization)
  - `verification_agent.py` — Agent 3: Deterministic private-evidence question generation, local answer scoring (never sent to Gemini), attempt limits, finder review escalation
  - `recovery_agent.py` — Agent 4: Safe campus pickup coordination, atomic Firestore transaction locking, dual-party handover confirmation
  - `orchestrator.py` — Central stateful event pipeline connecting all 4 agents with persisted logs & retry support
- `app/services/firestore_service.py` — Bounded queries, collection accessors, private data isolation, atomic transactions
- `app/routes/`
  - `pages.py` — All 11 Jinja2 HTML page routes + `/healthz`
  - `api.py` — REST JSON endpoints (`/api/reports/*`, `/api/vision/analyze`, `/api/matches/*`, `/api/verifications/*`, `/api/recoveries/*`, `/api/notifications/*`, `/api/agents/*`, `/api/images/<report_id>`)
- `app/templates/` — `base.html` + 11 Stitch-faithful templates + error pages
- `app/static/` — `css/design-system.css`, `css/animations.css`, `js/app.js`, `js/auth.js`, `js/animations.js`, `js/scanner.js`, `js/matchboard.js`, `js/recovery.js`
- `tests/` — Comprehensive Pytest suite covering unit, security, matching math, privacy isolation, state transitions, and API flows

## Acceptance Criteria Checklist
- [ ] All 11 screens match Stitch design system and work on desktop & mobile
- [ ] Firebase Anonymous Auth with server-side ID token verification (zero prod bypass)
- [ ] Lost & Found report persistence in Firestore with EXIF-stripped compressed images
- [ ] Real Gemini Vision analysis + animated scanner + SHA-256 cache + fallback
- [ ] Automatic Detective matching (40/35/15/10 normalized weights) + Matchboard UI
- [ ] Secure single-question Verification without leaking expected answers + Finder approval
- [ ] Atomic Recovery workflow + dual handover confirmation + CASE CLOSED stamp & confetti
- [ ] Real Agent Intelligence Feed with live logs & retry controls
- [ ] Real Notifications with read/unread states & active-tab-aware polling
- [ ] Pytest suite passing + Browser E2E two-session test passing
- [ ] Deployed on Cloud Run (`findingit-ai`) with `/healthz` 200 OK
- [ ] Public GitHub repo with single `main` branch, < 10 MB, zero secrets
