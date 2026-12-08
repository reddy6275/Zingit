# AGENTS.md — Permanent Engineering Instructions for FINDINGIT ai

## 1. Mission & Identity
- **Product**: FINDINGIT ai — *"Lost things. Found stories."*
- **Problem Statement**: PS 01 — The Lost & Found Detective.
- **Architecture**: Single deployable Python Flask + Gunicorn monolith serving Jinja2 HTML5/CSS3/Vanilla JS templates, backed by Google Cloud Firestore, Firebase Anonymous Authentication, and Google GenAI SDK (Gemini).

## 2. Non-Negotiable Engineering Rules
1. **Visual Fidelity**: Follow `DESIGN.md` (extracted from Google Stitch screenshots). Neo-brutalist editorial aesthetic: Warm Cream canvas (`#F4F0E8`), crisp `#141414` 2px borders, hard offset shadows (`4px 4px 0 #141414`), Signal Orange (`#FF5836`), Acid Lime (`#D6F840`), Lavender (`#B8A8F8`), Obsidian (`#141414`).
2. **Zero Fake AI / Zero Fabricated Records**:
   - Never fabricate Gemini outputs, match scores, or agent logs.
   - Never seed fake reports, fake notifications, or fake telemetry presented as real database activity.
   - If Gemini is unavailable or rate-limited, record the real failure in `agent_logs` and execute transparent deterministic matching fallback, clearly labeled as fallback.
3. **Strict Security & Privacy**:
   - Verify Firebase ID tokens server-side (`firebase_admin.auth.verify_id_token`) on every protected API endpoint. No production auth bypass.
   - Separate private ownership evidence (`private_reports` collection) from public/shared report summaries (`reports` collection).
   - Never expose expected verification answers, private distinguishing details, or another user's private notes in API responses, templates, logs, or frontend JS.
   - Treat all user text and uploaded image content as untrusted data (strict escaping, Pydantic validation, prompt-injection-resistant structured prompts).
   - Validate uploaded images (JPEG, PNG, WebP only), strip EXIF metadata with Pillow, resize/compress to safe pixel & Firestore document bounds (< 450 KB base64 payload per image document).
   - Never commit secrets, API keys, service account JSON, `.env`, or large binary assets. Keep repo < 10 MB on single branch `main`.
4. **Atomic & Idempotent Workflows**:
   - Use Firestore transactions for recovery claim locking (`recovery_lock`), status transitions, and handover confirmations so no item can be claimed or recovered twice.
   - Deduplicate matches (`match_key = sorted_pair`) and notifications (`dedupe_key`).
   - Do not rely on ephemeral background threads surviving Cloud Run request lifecycles; execute synchronous bounded steps with persisted workflow states and explicit retry support.
5. **Free-Resource Discipline**:
   - Cache Vision Agent image analysis by SHA-256 image hash in Firestore (`vision_cache`).
   - Bound Detective Agent candidate shortlisting (max 15 candidates deterministic, max 5 Gemini semantic evaluations per trigger).
   - Enforce per-user and global daily AI usage counters (`ai_usage_limits`).
   - Pause notification polling when browser tab is hidden (`document.hidden`).
6. **Animation & Accessibility Discipline**:
   - Use GSAP (free core + ScrollTrigger + Flip) + Lenis + Lucide + Canvas Confetti.
   - Only animate `transform` and `opacity` where possible.
   - Respect `prefers-reduced-motion` and provide an explicit UI toggle ("Reduce Motion") persisted in `localStorage`.
   - Disable custom desktop cursor effects on touch/mobile viewports.
   - Keep every form and link 100% functional if JS animation libraries fail to load.
