"""Authenticated JSON API endpoints for FINDINGIT ai."""

from __future__ import annotations

import base64
import logging
import uuid

from flask import Blueprint, Response, g, jsonify, request
from pydantic import ValidationError

from app.agents import orchestrator, recovery_agent, verification_agent, vision_agent
from app.auth import issue_local_dev_token, require_auth
from app.config import is_local_dev_mode
from app.schemas import (
    FinderDecisionInput,
    PickupProposalInput,
    ReportCreateInput,
    ReportUpdateInput,
    SAFE_CAMPUS_LOCATIONS,
    VerificationAnswerInput,
)
from app.security import ImageValidationError, process_uploaded_image, rate_limiter
from app.services.firestore_service import DatabaseUnavailableError, RecoveryConflictError, store, utc_now_iso

logger = logging.getLogger(__name__)

api_bp = Blueprint("api", __name__, url_prefix="/api")


def _db_error_response(exc: DatabaseUnavailableError):
    return jsonify({"error": str(exc)}), 503


def _pydantic_error_details(exc: ValidationError) -> list[dict[str, str]]:
    return [{"field": ".".join(str(x) for x in e.get("loc", [])), "message": str(e.get("msg", "Invalid value"))} for e in exc.errors()]


@api_bp.post("/local-auth/session")
def local_dev_session():
    """Issue a signed local-dev anonymous session token ONLY when LOCAL_DEV_MODE=true in local development."""
    if not is_local_dev_mode():
        return jsonify({"error": "Local development auth is disabled."}), 404
    body = request.get_json(silent=True) or {}
    requested_uid = str(body.get("uid") or "").strip()
    uid = requested_uid if requested_uid.startswith("local_") and len(requested_uid) >= 10 else f"local_{uuid.uuid4().hex[:12]}"
    token = issue_local_dev_token(uid)
    return jsonify({"uid": uid, "token": token, "mode": "local_dev"}), 200


@api_bp.get("/me")
@require_auth
def get_me():
    """Return authenticated user profile and dashboard summary."""
    try:
        stats = store.get_dashboard_stats(g.uid)
        return jsonify({"uid": g.uid, "is_anonymous": True, "stats": stats}), 200
    except DatabaseUnavailableError as exc:
        return _db_error_response(exc)


@api_bp.get("/dashboard")
@require_auth
def get_dashboard():
    """Return real Firestore-backed dashboard counts, recent cases, matches, notifications, and agent logs."""
    try:
        stats = store.get_dashboard_stats(g.uid)
        my_reports = store.list_user_reports(g.uid, limit=6)
        my_matches = store.list_user_matches(g.uid, limit=6)
        notifications = store.list_notifications(g.uid, limit=6)
        agent_logs = store.list_agent_logs(limit=8)
        return jsonify(
            {
                "uid": g.uid,
                "stats": stats,
                "recent_reports": my_reports,
                "recent_matches": my_matches,
                "recent_notifications": notifications,
                "agent_pulse": [
                    {
                        "log_id": l["log_id"],
                        "agent_name": l["agent_name"],
                        "status": l["status"],
                        "summary": l["summary"],
                        "created_at": l["created_at"],
                    }
                    for l in agent_logs
                ],
            }
        ), 200
    except DatabaseUnavailableError as exc:
        return _db_error_response(exc)


@api_bp.post("/vision/analyze")
@require_auth
def analyze_image():
    """Upload an item image, strip EXIF, compress, and analyze via Gemini Vision Agent."""
    if not rate_limiter.allow(f"vision:{g.uid}", limit=20, window_seconds=300):
        return jsonify({"error": "Too many image scan requests. Please wait a moment."}), 429

    file = request.files.get("image")
    if not file:
        return jsonify({"error": "No image file provided under field 'image'."}), 400

    raw_bytes = file.read()
    try:
        clean_bytes, mime_type, sha256_hex, width, height = process_uploaded_image(raw_bytes)
    except ImageValidationError as exc:
        return jsonify({"error": str(exc)}), 400

    try:
        result = vision_agent.analyze_item_image(
            image_bytes=clean_bytes,
            mime_type=mime_type,
            sha256_hex=sha256_hex,
            uid=g.uid,
        )
        result["image_meta"] = {
            "sha256": sha256_hex,
            "mime_type": mime_type,
            "width": width,
            "height": height,
            "size_bytes": len(clean_bytes),
        }
        return jsonify(result), 200
    except DatabaseUnavailableError as exc:
        return _db_error_response(exc)


@api_bp.post("/reports")
@require_auth
def create_report():
    """Submit a Lost or Found report (JSON or multipart/form-data with optional image) and trigger Detective matching."""
    if not rate_limiter.allow(f"report:{g.uid}", limit=25, window_seconds=300):
        return jsonify({"error": "Rate limit reached for report creation."}), 429

    image_doc = None
    image_hash = ""
    has_image = False

    if request.content_type and request.content_type.startswith("multipart/form-data"):
        payload = {
            "report_type": request.form.get("report_type", ""),
            "item_name": request.form.get("item_name", ""),
            "category": request.form.get("category", ""),
            "brand": request.form.get("brand", "unknown"),
            "color": request.form.get("color", "unknown"),
            "material": request.form.get("material", "unknown"),
            "shape": request.form.get("shape", "unknown"),
            "description": request.form.get("description", ""),
            "location": request.form.get("location", ""),
            "event_date": request.form.get("event_date", ""),
            "event_time": request.form.get("event_time", ""),
            "private_details": request.form.get("private_details", ""),
            "private_question_hint": request.form.get("private_question_hint", ""),
            "ai_analyzed": request.form.get("ai_analyzed", "false").lower() == "true",
            "ai_features": [f.strip() for f in request.form.get("ai_features", "").split(",") if f.strip()],
        }
        img_file = request.files.get("image")
        if img_file and img_file.filename:
            try:
                clean_bytes, mime_type, sha256_hex, width, height = process_uploaded_image(img_file.read())
                has_image = True
                image_hash = sha256_hex
                image_doc = {
                    "mime_type": mime_type,
                    "data_b64": base64.b64encode(clean_bytes).decode("ascii"),
                    "sha256": sha256_hex,
                    "width": width,
                    "height": height,
                }
            except ImageValidationError as exc:
                return jsonify({"error": str(exc)}), 400
    else:
        payload = request.get_json(silent=True) or {}

    try:
        validated = ReportCreateInput(**payload)
    except ValidationError as exc:
        return jsonify({"error": "Invalid report fields.", "details": _pydantic_error_details(exc)}), 400

    report_id = f"rep_{uuid.uuid4().hex[:14]}"
    prefix = "LST" if validated.report_type == "lost" else "FND"
    case_ref = f"FI-{prefix}-{uuid.uuid4().hex[:6].upper()}"
    now = utc_now_iso()

    # Never store private_details on public/shared report doc
    report_doc = {
        "report_id": report_id,
        "case_ref": case_ref,
        "uid": g.uid,
        "report_type": validated.report_type,
        "item_name": validated.item_name,
        "category": validated.category,
        "brand": validated.brand or "unknown",
        "color": validated.color or "unknown",
        "material": validated.material or "unknown",
        "shape": validated.shape or "unknown",
        "description": validated.description,
        "location": validated.location,
        "event_date": validated.event_date,
        "event_time": validated.event_time,
        "status": "open",
        "has_image": has_image,
        "image_hash": image_hash or validated.image_hash,
        "ai_analyzed": validated.ai_analyzed,
        "ai_features": validated.ai_features,
        "recovered_match_id": "",
        "created_at": now,
        "updated_at": now,
    }

    private_doc = None
    if validated.private_details or validated.private_question_hint:
        private_doc = {
            "report_id": report_id,
            "uid": g.uid,
            "private_details": validated.private_details,
            "private_question_hint": validated.private_question_hint,
            "updated_at": now,
        }

    if image_doc:
        image_doc["report_id"] = report_id
        image_doc["uid"] = g.uid
        image_doc["created_at"] = now

    try:
        store.create_report(report_doc, private_doc=private_doc, image_doc=image_doc)

        # Auto-run Vision Agent on uploaded Lost/Found images if not already AI-synced
        if image_doc and not report_doc.get("ai_analyzed"):
            raw_clean = base64.b64decode(image_doc["data_b64"])
            vis = vision_agent.analyze_item_image(
                image_bytes=raw_clean,
                mime_type=image_doc["mime_type"],
                sha256_hex=image_doc["sha256"],
                uid=g.uid,
                report_id=report_id,
            )
            if vis.get("ok"):
                attrs = vis.get("attributes") or {}
                enrich = {
                    "ai_analyzed": True,
                    "ai_features": report_doc["ai_features"] or attrs.get("visible_features", []),
                }
                for fld in ("brand", "color", "material", "shape"):
                    cur_val = (report_doc.get(fld) or "unknown").lower()
                    new_val = (attrs.get(fld) or "unknown").strip()
                    if cur_val in ("", "unknown") and new_val and new_val.lower() != "unknown":
                        enrich[fld] = new_val
                report_doc = store.update_report(report_id, enrich) or report_doc

        matches = orchestrator.on_report_submitted(report_doc, g.uid)
        refreshed = store.get_report(report_id) or report_doc
        return jsonify(
            {
                "report": refreshed,
                "matches_found": len(matches),
                "matches": matches,
            }
        ), 201
    except DatabaseUnavailableError as exc:
        return _db_error_response(exc)


@api_bp.get("/reports")
@require_auth
def list_my_reports():
    """List reports owned by the authenticated user with optional search/filter."""
    try:
        reports = store.list_user_reports(g.uid, limit=100)
        q = (request.args.get("q") or "").strip().lower()
        cat = (request.args.get("category") or "").strip().lower()
        status = (request.args.get("status") or "").strip().lower()
        rtype = (request.args.get("type") or "").strip().lower()

        filtered = []
        for r in reports:
            if rtype and rtype != "all" and (r.get("report_type") or "").lower() != rtype:
                continue
            if cat and cat != "all" and (r.get("category") or "").lower() != cat:
                continue
            if status and status != "all" and (r.get("status") or "").lower() != status:
                continue
            if q:
                hay = f"{r.get('case_ref','')} {r.get('item_name','')} {r.get('brand','')} {r.get('location','')} {r.get('description','')}".lower()
                if q not in hay:
                    continue
            filtered.append(r)

        return jsonify({"reports": filtered}), 200
    except DatabaseUnavailableError as exc:
        return _db_error_response(exc)


@api_bp.get("/reports/<report_id>")
@require_auth
def get_report_detail(report_id: str):
    """Get a single report owned by the authenticated user (never exposes others' private info)."""
    try:
        report = store.get_report(report_id)
        if not report:
            return jsonify({"error": "Report not found."}), 404
        if report["uid"] != g.uid:
            return jsonify({"error": "Forbidden: you do not own this report."}), 403

        priv = store.get_private_report(report_id) or {}
        matches = [
            m
            for m in store.list_user_matches(g.uid, limit=50)
            if m["lost_report_id"] == report_id or m["found_report_id"] == report_id
        ]
        return jsonify(
            {
                "report": report,
                "private_details": priv.get("private_details", ""),
                "matches": matches,
            }
        ), 200
    except DatabaseUnavailableError as exc:
        return _db_error_response(exc)


@api_bp.patch("/reports/<report_id>")
@require_auth
def update_report(report_id: str):
    """Update an open/matched report owned by the user and re-run Detective matching."""
    try:
        report = store.get_report(report_id)
        if not report:
            return jsonify({"error": "Report not found."}), 404
        if report["uid"] != g.uid:
            return jsonify({"error": "Forbidden."}), 403
        if report.get("status") in ("recovered", "closed"):
            return jsonify({"error": "Cannot edit a closed or recovered report."}), 400

        payload = request.get_json(silent=True) or {}
        try:
            validated = ReportUpdateInput(**payload)
        except ValidationError as exc:
            return jsonify({"error": "Invalid update payload.", "details": _pydantic_error_details(exc)}), 400

        updates = {k: v for k, v in validated.model_dump().items() if v is not None}
        if not updates:
            return jsonify({"report": report, "matches_found": 0}), 200

        updated = store.update_report(report_id, updates)
        matches = orchestrator.on_report_submitted(updated, g.uid)
        return jsonify({"report": updated, "matches_found": len(matches)}), 200
    except DatabaseUnavailableError as exc:
        return _db_error_response(exc)


@api_bp.post("/reports/<report_id>/close")
@require_auth
def close_report(report_id: str):
    """Close a report owned by the authenticated user."""
    try:
        report = store.get_report(report_id)
        if not report:
            return jsonify({"error": "Report not found."}), 404
        if report["uid"] != g.uid:
            return jsonify({"error": "Forbidden."}), 403
        if report.get("status") == "recovered":
            return jsonify({"error": "Recovered reports are already complete."}), 400

        updated = store.update_report(report_id, {"status": "closed"})
        return jsonify({"report": updated}), 200
    except DatabaseUnavailableError as exc:
        return _db_error_response(exc)


@api_bp.get("/images/<report_id>")
@require_auth
def get_authorized_image(report_id: str):
    """Serve an uploaded item image only to the report owner or a matched counterparty."""
    try:
        report = store.get_report(report_id)
        if not report:
            return jsonify({"error": "Image not found."}), 404

        authorized = report["uid"] == g.uid
        if not authorized:
            user_matches = store.list_user_matches(g.uid, limit=100)
            authorized = any(
                m["lost_report_id"] == report_id or m["found_report_id"] == report_id
                for m in user_matches
            )

        if not authorized:
            return jsonify({"error": "Forbidden: unauthorized image access."}), 403

        img_doc = store.get_report_image(report_id)
        if not img_doc:
            return jsonify({"error": "No image stored for this report."}), 404

        raw = base64.b64decode(img_doc["data_b64"])
        resp = Response(raw, mimetype=img_doc.get("mime_type", "image/webp"))
        resp.headers["Cache-Control"] = "private, max-age=300"
        return resp
    except DatabaseUnavailableError as exc:
        return _db_error_response(exc)


@api_bp.get("/matches")
@require_auth
def list_matches():
    """List all matches involving the authenticated user."""
    try:
        matches = store.list_user_matches(g.uid, limit=50)
        return jsonify({"matches": matches}), 200
    except DatabaseUnavailableError as exc:
        return _db_error_response(exc)


@api_bp.get("/matches/<match_id>")
@require_auth
def get_match_detail(match_id: str):
    """Return full Matchboard evidence for a match involving the authenticated user."""
    try:
        match = store.get_match(match_id)
        if not match:
            return jsonify({"error": "Match not found."}), 404
        if g.uid not in (match["lost_uid"], match["found_uid"]):
            return jsonify({"error": "Forbidden: you are not part of this match."}), 403

        lost_report = store.get_report(match["lost_report_id"]) or {}
        found_report = store.get_report(match["found_report_id"]) or {}
        verif = store.get_verification(match_id)
        rec = store.get_recovery(match_id)

        # Strip any internal/uid fields not needed; NEVER read private_reports here
        return jsonify(
            {
                "match": match,
                "lost_report": lost_report,
                "found_report": found_report,
                "viewer_role": "claimant" if g.uid == match["lost_uid"] else "finder",
                "verification": verification_agent.sanitize_verification_for_client(verif, g.uid) if verif else None,
                "recovery": rec,
            }
        ), 200
    except DatabaseUnavailableError as exc:
        return _db_error_response(exc)


@api_bp.get("/verifications/<match_id>")
@require_auth
def get_verification(match_id: str):
    """Get or initialize the safe ownership verification audit for a match."""
    try:
        match = store.get_match(match_id)
        if not match:
            return jsonify({"error": "Match not found."}), 404
        if g.uid not in (match["lost_uid"], match["found_uid"]):
            return jsonify({"error": "Forbidden."}), 403

        verif = verification_agent.start_or_get_verification(match, g.uid)
        return jsonify(
            {
                "match": match,
                "verification": verification_agent.sanitize_verification_for_client(verif, g.uid),
            }
        ), 200
    except PermissionError as exc:
        return jsonify({"error": str(exc)}), 403
    except DatabaseUnavailableError as exc:
        return _db_error_response(exc)


@api_bp.post("/verifications/<match_id>/answer")
@require_auth
def submit_verification_answer(match_id: str):
    """Submit a single private ownership verification answer."""
    try:
        match = store.get_match(match_id)
        if not match:
            return jsonify({"error": "Match not found."}), 404
        payload = request.get_json(silent=True) or {}
        try:
            validated = VerificationAnswerInput(**payload)
        except ValidationError as exc:
            return jsonify({"error": "Invalid verification answer.", "details": _pydantic_error_details(exc)}), 400

        verif = verification_agent.submit_verification_answer(match, g.uid, validated.answer)
        return jsonify({"verification": verification_agent.sanitize_verification_for_client(verif, g.uid)}), 200
    except PermissionError as exc:
        return jsonify({"error": str(exc)}), 403
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except DatabaseUnavailableError as exc:
        return _db_error_response(exc)


@api_bp.post("/verifications/<match_id>/escalate")
@require_auth
def escalate_verification(match_id: str):
    """Submit case for manual finder review."""
    try:
        match = store.get_match(match_id)
        if not match:
            return jsonify({"error": "Match not found."}), 404
        verif = verification_agent.escalate_to_finder_review(match, g.uid)
        return jsonify({"verification": verification_agent.sanitize_verification_for_client(verif, g.uid)}), 200
    except PermissionError as exc:
        return jsonify({"error": str(exc)}), 403
    except DatabaseUnavailableError as exc:
        return _db_error_response(exc)


@api_bp.post("/verifications/<match_id>/decision")
@require_auth
def decide_verification(match_id: str):
    """Finder approves or rejects an ownership verification claim."""
    try:
        match = store.get_match(match_id)
        if not match:
            return jsonify({"error": "Match not found."}), 404
        payload = request.get_json(silent=True) or {}
        try:
            validated = FinderDecisionInput(**payload)
        except ValidationError as exc:
            return jsonify({"error": "Invalid decision payload.", "details": _pydantic_error_details(exc)}), 400

        if validated.decision == "approve":
            res = orchestrator.on_finder_approved(match, g.uid, validated.note)
            return jsonify(
                {
                    "verification": verification_agent.sanitize_verification_for_client(res["verification"], g.uid),
                    "recovery": res["recovery"],
                }
            ), 200

        verif = verification_agent.finder_decide_claim(match, g.uid, "reject", validated.note)
        return jsonify({"verification": verification_agent.sanitize_verification_for_client(verif, g.uid)}), 200
    except PermissionError as exc:
        return jsonify({"error": str(exc)}), 403
    except RecoveryConflictError as exc:
        return jsonify({"error": str(exc)}), 409
    except DatabaseUnavailableError as exc:
        return _db_error_response(exc)


@api_bp.get("/recoveries/<match_id>")
@require_auth
def get_recovery(match_id: str):
    """Get recovery tracking state and safe campus locations."""
    try:
        match = store.get_match(match_id)
        if not match:
            return jsonify({"error": "Match not found."}), 404
        if g.uid not in (match["lost_uid"], match["found_uid"]):
            return jsonify({"error": "Forbidden."}), 403

        rec = store.get_recovery(match_id)
        if not rec:
            return jsonify({"error": "Recovery has not started yet. Finder approval is required."}), 404

        return jsonify(
            {
                "recovery": rec,
                "viewer_role": "claimant" if g.uid == rec["claimant_uid"] else "finder",
                "safe_locations": SAFE_CAMPUS_LOCATIONS,
            }
        ), 200
    except DatabaseUnavailableError as exc:
        return _db_error_response(exc)


@api_bp.post("/recoveries/<match_id>/propose")
@require_auth
def propose_pickup(match_id: str):
    """Propose public campus pickup location, date, and time."""
    payload = request.get_json(silent=True) or {}
    try:
        validated = PickupProposalInput(**payload)
    except ValidationError as exc:
        return jsonify({"error": "Invalid pickup schedule.", "details": _pydantic_error_details(exc)}), 400

    try:
        rec = recovery_agent.propose_pickup(
            match_id=match_id,
            actor_uid=g.uid,
            pickup_location=validated.pickup_location,
            pickup_date=validated.pickup_date,
            pickup_time=validated.pickup_time,
            notes=validated.notes,
        )
        return jsonify({"recovery": rec}), 200
    except PermissionError as exc:
        return jsonify({"error": str(exc)}), 403
    except (ValueError, RecoveryConflictError) as exc:
        return jsonify({"error": str(exc)}), 400
    except DatabaseUnavailableError as exc:
        return _db_error_response(exc)


@api_bp.post("/recoveries/<match_id>/accept")
@require_auth
def accept_pickup(match_id: str):
    """Counterparty accepts proposed campus pickup schedule."""
    try:
        rec = recovery_agent.accept_pickup(match_id, g.uid)
        return jsonify({"recovery": rec}), 200
    except PermissionError as exc:
        return jsonify({"error": str(exc)}), 403
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except DatabaseUnavailableError as exc:
        return _db_error_response(exc)


@api_bp.post("/recoveries/<match_id>/confirm")
@require_auth
def confirm_handover(match_id: str):
    """Record owner or finder handover confirmation; case closes only when both confirm."""
    try:
        rec = recovery_agent.confirm_handover(match_id, g.uid)
        return jsonify({"recovery": rec}), 200
    except PermissionError as exc:
        return jsonify({"error": str(exc)}), 403
    except RecoveryConflictError as exc:
        return jsonify({"error": str(exc)}), 409
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except DatabaseUnavailableError as exc:
        return _db_error_response(exc)


@api_bp.get("/notifications")
@require_auth
def list_notifications():
    """Return authenticated user's notifications and unread count."""
    try:
        items = store.list_notifications(g.uid, limit=40)
        unread_count = sum(1 for n in items if not n.get("read"))
        return jsonify({"notifications": items, "unread_count": unread_count}), 200
    except DatabaseUnavailableError as exc:
        return _db_error_response(exc)


@api_bp.post("/notifications/<notification_id>/read")
@require_auth
def mark_notification_read(notification_id: str):
    try:
        ok = store.mark_notification_read(g.uid, notification_id)
        if not ok:
            return jsonify({"error": "Notification not found."}), 404
        return jsonify({"ok": True}), 200
    except PermissionError as exc:
        return jsonify({"error": str(exc)}), 403
    except DatabaseUnavailableError as exc:
        return _db_error_response(exc)


@api_bp.post("/notifications/read-all")
@require_auth
def mark_all_notifications_read():
    try:
        updated = store.mark_all_notifications_read(g.uid)
        return jsonify({"ok": True, "updated": updated}), 200
    except DatabaseUnavailableError as exc:
        return _db_error_response(exc)


@api_bp.get("/agents/feed")
@require_auth
def get_agent_feed():
    """Return real backend execution logs and aggregate metrics for the 4 agents."""
    try:
        logs = store.list_agent_logs(limit=60)
        agents_meta = [
            {
                "id": "vision",
                "code": "01 // VISION AGENT",
                "name": "Vision Agent",
                "role": "Gemini multimodal item recognition, EXIF stripping & attribute caching",
            },
            {
                "id": "detective",
                "code": "02 // DETECTIVE AGENT",
                "name": "Detective Agent",
                "role": "Candidate shortlisting & weighted similarity analysis (40/35/15/10)",
            },
            {
                "id": "verification",
                "code": "03 // VERIFICATION AGENT",
                "name": "Verification Agent",
                "role": "Local deterministic private-evidence challenge & finder approval gate",
            },
            {
                "id": "recovery",
                "code": "04 // RECOVERY AGENT",
                "name": "Recovery Agent",
                "role": "Atomic item locking, campus pickup coordination & dual handover",
            },
        ]
        for meta in agents_meta:
            agent_logs = [l for l in logs if l.get("agent_name") == meta["id"]]
            meta["success_count"] = sum(1 for l in agent_logs if l.get("status") == "success")
            meta["failed_count"] = sum(1 for l in agent_logs if l.get("status") == "failed")
            meta["latest_event"] = agent_logs[0] if agent_logs else None

        return jsonify({"agents": agents_meta, "logs": logs}), 200
    except DatabaseUnavailableError as exc:
        return _db_error_response(exc)


@api_bp.post("/agents/retry/<log_id>")
@require_auth
def retry_agent_event(log_id: str):
    """Retry a failed retryable agent event."""
    if not rate_limiter.allow(f"retry:{g.uid}", limit=10, window_seconds=300):
        return jsonify({"error": "Retry rate limit reached."}), 429
    try:
        result = orchestrator.retry_failed_agent_event(log_id, g.uid)
        return jsonify({"ok": True, "result": result}), 200
    except PermissionError as exc:
        return jsonify({"error": str(exc)}), 403
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except DatabaseUnavailableError as exc:
        return _db_error_response(exc)
