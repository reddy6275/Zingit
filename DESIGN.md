# DESIGN.md — FINDINGIT ai Design System

Extracted directly from the 11 Google Stitch reference screens.

## 1. Aesthetic Direction
**Neo-Brutalist Editorial Investigation Studio** — Combines high-contrast tactile paper dossier cards, crisp 2px ink borders, hard offset drop shadows, monospace case metadata, and bold color-blocking (Signal Orange, Acid Lime, Lavender, Obsidian Black) over a warm cream architectural dot/grid canvas.

## 2. Color Palette

| Token | Hex | Usage |
| :--- | :--- | :--- |
| `--bg-canvas` | `#F4F0E8` | Primary page background (warm archival cream with subtle `#E2DDD2` 24px grid) |
| `--bg-sand` | `#EAE4D8` | Secondary containers, form inputs, dropzones, private evidence callout box |
| `--bg-surface` | `#FFFFFF` | Primary dossier cards, modal sheets, navigation bar |
| `--bg-obsidian` | `#141414` | High-contrast ink, dark command cards, AI scanner frame, Intelligence Feed screen |
| `--bg-obsidian-2` | `#1E1E1E` | Elevated dark surfaces inside Intelligence Feed & Match Score card |
| `--ink-primary` | `#141414` | Primary headings, body text, 2px borders, hard box shadows |
| `--ink-muted` | `#57534E` | Secondary metadata, helper captions, timestamps |
| `--ink-on-dark` | `#F4F0E8` | Text on Obsidian surfaces |
| `--accent-orange` | `#FF5836` | Primary action CTA (Report Lost, Submit Dossier, Verify Ownership, Confirm) |
| `--accent-orange-soft` | `#FFE5DF` | Soft alert / warm tint |
| `--accent-lime` | `#D6F840` | Secondary high-energy CTA (Report Found, 94% Match Score, AI Sync badges) |
| `--accent-lavender` | `#B8A8F8` | Auth/Cases pill, Verification/Agent #3 accent, Recovery In Progress badge |
| `--accent-amber` | `#D87808` | Caution / manual review / private evidence badge |
| `--accent-crimson` | `#DC2626` | Error states, failed agent execution row, close/reject actions |
| `--border-color` | `#141414` | Universal crisp 2px solid structural framing |

## 3. Typography (Free Google Fonts)
- **Display / Headings**: `'Space Grotesk', sans-serif` — Weights 600, 700; tight tracking (`-0.03em`), strong editorial scale (`clamp(2.5rem, 5vw, 4.5rem)` for Hero).
- **Body / UI**: `'Plus Jakarta Sans', sans-serif` — Weights 400, 500, 600, 700; clean readability (`15px–16px`, line-height `1.55`).
- **Monospace / Case IDs / Badges**: `'JetBrains Mono', monospace` — Weights 500, 700; uppercase micro-labels (`11px–12px`, `letter-spacing: 0.08em`), case references (`FI-2026-XXXX`), match percentages, and live agent logs.

## 4. Surfaces, Borders & Elevation
- **Neo-Brutalist Card**: `background: var(--bg-surface); border: 2px solid #141414; border-radius: 4px; box-shadow: 4px 4px 0 #141414;`
- **Interactive Hover Lift**: `transform: translate(-2px, -2px); box-shadow: 6px 6px 0 #141414;`
- **Active Press**: `transform: translate(2px, 2px); box-shadow: 2px 2px 0 #141414;`
- **Tag / Pill**: `border: 1.5px solid #141414; border-radius: 3px; font-family: var(--font-mono); font-size: 11px; font-weight: 700; text-transform: uppercase; padding: 3px 8px;`

## 5. Navigation & Layout Shell
- **Top Sticky Navigation Bar**: Full-width `#FFFFFF` bar with bottom `2px solid #141414`.
  - Left: Square obsidian emblem + `FINDINGIT` bold wordmark + Signal Orange `ai` badge.
  - Center links: `Command HQ` (`/dashboard`), `Report Lost` (`/report/lost`), `Report Found` (`/report/found`), `The Matchboard` (`/matches`), `My Cases` (`/cases`), `Intelligence Feed` (`/agents`).
  - Right controls: Notification bell (`/notifications`) with live unread badge, `Reduce Motion` toggle, and Lavender user/session pill (`ANON #XXXX` + `/auth`).
  - Active nav link receives crisp Obsidian (`#141414`) or contextual color pill highlight (`#FF5836` on Report Lost/Found, `#D6F840` on Matchboard/Agents).
- **Responsive Breakpoints**:
  - Desktop (`>= 1024px`): Multi-column asymmetric bento grids (matching screenshots).
  - Tablet (`768px–1023px`): 2-column grid collapse.
  - Mobile (`< 768px`): Single-column stack, collapsible hamburger drawer nav, touch-friendly 44px+ buttons, custom cursor disabled.

## 6. Screen-by-Screen Visual Blueprint (Matching 11 Stitch Screenshots)
1. **Landing Page (`/`)**: Warm grid hero ("LOST? NOT FOR LONG."), dual Orange/Lime CTA cards, animated SVG magnifying-glass dossier card, full-width Obsidian ticker marquee, "How Lost & Found Collide" 3-card Matchboard preview (`94%`), 4 color-blocked Agent cards (`White`, `Lime`, `Lavender`, `Obsidian`), and Signal Orange "Enter Investigation HQ" footer CTA.
2. **Auth / Session Gate (`/auth`)**: Anonymous session card explaining browser-scoped Firebase Anonymous Auth, instant one-click entry, UID badge, and link to existing cases.
3. **Dashboard (`/dashboard`)**: 3-card bento hero ("Lost things. Found stories." + Report Lost Orange + Report Found Lime), 4 KPI counters (`White`, `Lime`, `Lavender`, `Obsidian`), bottom 2-column split (Latest Match Preview + Obsidian Live Agent Pulse).
4. **Report Lost (`/report/lost`)**: Top black case-ref bar + white "Digital Investigation Dossier" card (Left: photo dropzone + black privacy shield; Right: Item details, Time & Location, Sand-highlighted Private Ownership Evidence box + Orange submit CTA).
5. **Report Found (`/report/found`)**: "AI Evidence Scanner" header + Obsidian live scanner frame (corner brackets, animated scan beam, `Analyze with AI` Orange button) paired with white "Extracted Visual Attributes" card (`AI SYNC` Lime badge) + Step 2 white dossier card with black private details box.
6. **AI Matchboard (`/matches` & `/matches/<id>`)**: "Side-by-Side Evidence Comparison" — Orange Lost Card (left) + Obsidian 94% Score Card with weighted breakdown bars & SVG connection lines (center) + Lime Found Card (right); below: Supporting/Contradictory/Missing Evidence card + Lavender Detective Explanation card.
7. **Ownership Verification (`/verify/<match_id>`)**: `CASE Audit` header + attempt counter + black privacy banner + single-question progressive challenge card with orange progress bar + Finder Review / Finder Approval decision panel.
8. **My Cases (`/cases`)**: "Digital Investigation Folders" with search bar, category/status filter tabs, and 2-column folder cards featuring colored top status strips, thumbnails, and full-width action buttons.
9. **Intelligence Feed (`/agents`)**: Obsidian dark command surface (`#141414`), 4 agent summary cards across top, and chronological telemetry stream with colored agent badges and crimson error rows with working Retry buttons.
10. **Notifications (`/notifications`)**: "Signal Receiver" with `MARK ALL READ` button and stacked sharp-bordered alert cards (`NEW MATCH` Lime, `ACTION REQUIRED` Orange, `CASE CLOSED` Sand/Dark).
11. **Recovery Tracking (`/recovery/<match_id>`)**: "Animated Recovery Timeline" — 7-step vertical progress checklist (left) + Obsidian pickup coordination & dual handover confirmation panel (right) culminating in an animated `CASE CLOSED` stamp and Canvas Confetti celebration.
