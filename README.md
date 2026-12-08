# ZINGIT

> **Lost things. Found stories.**
> *PS 01 — The Lost & Found Detective*

**ZINGIT** is an AI-powered multi-agent Lost & Found platform built with Python, Flask, Google Gemini (Google GenAI SDK), Google Cloud Firestore, Firebase Anonymous Authentication, and Cloud Run. It automatically connects lost-item dossiers with found-item submissions using multimodal image intelligence, weighted similarity matching, zero-leak ownership verification, and atomic dual-party campus handover tracking.

---

## Key Features

- **Experimental Neo-Brutalist Editorial UI**: Faithful 11-screen design system with warm archival grid canvas, crisp 2px ink borders, high-contrast Signal Orange / Acid Lime / Lavender / Obsidian surfaces, GSAP + ScrollTrigger animations, Lenis smooth scrolling, animated SVG evidence preview, and Canvas Confetti recovery celebration.
- **Zero-Registration Firebase Anonymous Auth**: Instant browser-specific identity verified server-side via Firebase Admin SDK ID tokens (`@require_auth`).
- **Real AI Evidence Scanner (Vision Agent)**: Drag-and-drop & mobile camera upload, Pillow EXIF-stripping + compression, SHA-256 Firestore caching, and Gemini structured JSON attribute extraction (`gemini-3.5-flash-lite`) with graceful manual fallback.
- **Autonomous Matching (Detective Agent)**: Automatic opposite-type candidate shortlisting, bounded Gemini semantic comparison, normalized 40/35/15/10 weighted scoring, and transparent heuristic explanations.
- **Zero-Leak Ownership Audit (Verification Agent)**: Progressive single-question challenges checked locally without exposing private expected answers or sending sensitive secrets to external AI, with mandatory finder approval.
- **Atomic Pickup & Handover (Recovery Agent)**: Firestore transactions lock matched items against duplicate claims, coordinate safe public campus pickup desks, and close the case (`CASE CLOSED`) only after both owner and finder confirm handover.
- **Live Intelligence Feed & Signal Receiver**: Real backend agent execution telemetry with failed-task retry controls and active-tab-aware notification polling.

---

## Multi-Agent Architecture

```
Lost/Found Submission
        │
        ▼
┌────────────────────┐      SHA-256 Cache &
│ 1. VISION AGENT    │─────▶EXIF-Stripped Image
│ (Gemini Multimodal)│
└─────────┬──────────┘
          │ Structured Attributes
          ▼
┌────────────────────┐      Weighted Score:
│ 2. DETECTIVE AGENT │─────▶40% Desc / 35% Visual
│ (Bounded Shortlist)│      15% Loc  / 10% Time
└─────────┬──────────┘
          │ Potential Match + Notifications
          ▼
┌────────────────────┐      Local Answer Audit
│ 3. VERIFICATION    │─────▶+ Mandatory Finder
│    AGENT           │      Approval Gate
└─────────┬──────────┘
          │ Approved Claim
          ▼
┌────────────────────┐      Atomic Firestore Lock
│ 4. RECOVERY AGENT  │─────▶Safe Campus Pickup
│                    │      + Dual Handover
└────────────────────┘
```

---

## Matching Algorithm

The Detective Agent computes a **heuristic similarity score (0–100%)**—explicitly labeled as a similarity indicator rather than proof of ownership:

| Signal | Base Weight | Behavior When Missing |
| :--- | :--- | :--- |
| Description Similarity | **40%** | Normalized out of active weight sum |
| Visual Attribute Similarity | **35%** | Normalized out of active weight sum |
| Location Similarity | **15%** | Normalized out of active weight sum |
| Timestamp Proximity | **10%** | Normalized out of active weight sum |

- **80–100%**: Strong potential match
- **65–79%**: Possible match
- **45–64%**: Weak match (surfaced with missing/contradictory evidence notes)
- **< 45%**: Filtered out to avoid noise

---

## Google Services & Technology Stack

- **Google Gemini (`google-genai`)**: Multimodal structured extraction & bounded semantic match reasoning.
- **Google Cloud Firestore**: Persistent collections (`users`, `reports`, `private_reports`, `report_images`, `vision_cache`, `matches`, `verifications`, `recoveries`, `notifications`, `agent_logs`, `ai_usage_limits`) with atomic transactions.
- **Firebase Anonymous Authentication (`firebase-admin` + Web SDK)**: Persistent browser identity and server-side ID token verification.
- **Google Cloud Run + Secret Manager**: Single containerized Flask + Gunicorn service (`zingit`).
- **Frontend**: HTML5, CSS3, Vanilla JS, Jinja2, GSAP + ScrollTrigger, Lenis, Lucide Icons, Canvas Confetti.

---

## Security & Privacy Architecture

- **Private Data Isolation**: Ownership-identifying clues live in `private_reports` and are never included in public report documents, match responses, or verification APIs. Direct browser access to Firestore is blocked via [firestore.rules](firestore.rules); all reads/writes go through the authenticated Flask backend.
- **Image Hardening**: Validates JPEG/PNG/WebP up to 5 MB, strips all EXIF metadata via Pillow, resizes/compresses within Firestore document limits, and serves images strictly through `/api/images/<report_id>` with Bearer token authorization.
- **Prompt Injection Defense**: User text is isolated inside `<untrusted_user_data>` tags and validated via Pydantic v2 schemas.
- **Abuse Controls**: Sliding-window rate limiting + per-user and global daily Gemini quota enforcement.

---

## Accessibility Features

- Skip-to-main-content link, semantic landmarks, and keyboard-accessible controls.
- Full support for `prefers-reduced-motion` plus an explicit header **Motion** toggle persisted in `localStorage`.
- Desktop cursor follower automatically disabled on touch/mobile devices and when motion is reduced.

---

## Local Setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate  |  Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
# Fill GOOGLE_CLOUD_PROJECT, GEMINI_API_KEY, and FIREBASE_* values in .env
python main.py
```

### Run Automated Tests

```bash
pytest -v
```

---

## Cloud Run Deployment (`zingit`)

```bash
gcloud run deploy zingit \
  --source . \
  --region asia-south1 \
  --allow-unauthenticated \
  --min-instances 0 \
  --max-instances 3 \
  --set-env-vars APP_ENV=production,USE_SECRET_MANAGER=true,GOOGLE_CLOUD_PROJECT=YOUR_PROJECT_ID
```

## Live Deployment & Verification

- **Health Check**: `GET /healthz`
- **Live Cloud Run URL**: *Pending deployment (see `PROGRESS.md`)*
- **Known Limitations**:
  - Anonymous Firebase sessions are browser-specific; clearing browser storage generates a new UID.
  - Small compressed evidence images are stored in Firestore `report_images` documents (< 450 KB base64) to avoid extra paid storage infrastructure for the hackathon MVP.
