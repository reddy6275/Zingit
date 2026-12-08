"""Central Orchestrator connecting Vision, Detective, Verification, and Recovery agents."""

from __future__ import annotations

import base64
from typing import Any

from app.agents import detective_agent, recovery_agent, verification_agent, vision_agent
from app.services.firestore_service import store


def on_report_submitted(report: dict[str, Any], actor_uid: str) -> list[dict[str, Any]]:
    """Run Detective matching immediately after a lost or found report is created/updated."""
    return detective_agent.find_matches_for_report(report, actor_uid)


def on_finder_approved(match: dict[str, Any], finder_uid: str, note: str = "") -> dict[str, Any]:
    """Approve ownership claim via Verification Agent and activate Recovery Agent."""
    verif = verification_agent.finder_decide_claim(match, finder_uid, "approve", note)
    recovery = recovery_agent.initialize_recovery(match)
    return {"verification": verif, "recovery": recovery}


def retry_failed_agent_event(log_id: str, actor_uid: str) -> dict[str, Any]:
    """Safely retry a failed agent task recorded in agent_logs."""
    log = store.get_agent_log(log_id)
    if not log:
        raise ValueError("Agent log entry not found.")
    if not log.get("retryable"):
        raise ValueError("This agent event is not retryable.")

    payload = log.get("retry_payload") or {}
    action = payload.get("action")
    report_id = payload.get("report_id") or log.get("report_id")

    if action == "vision_reanalyze" and report_id:
        report = store.get_report(report_id)
        img_doc = store.get_report_image(report_id)
        if not report or not img_doc:
            raise ValueError("Report or image not available for retry.")
        if report["uid"] != actor_uid:
            raise PermissionError("Only the report owner may retry image analysis.")
        raw_bytes = base64.b64decode(img_doc["data_b64"])
        result = vision_agent.analyze_item_image(
            image_bytes=raw_bytes,
            mime_type=img_doc["mime_type"],
            sha256_hex=img_doc["sha256"],
            uid=actor_uid,
            report_id=report_id,
        )
        if result.get("ok"):
            attrs = result["attributes"]
            updated = store.update_report(
                report_id,
                {
                    "ai_analyzed": True,
                    "ai_features": attrs.get("visible_features", []),
                    "material": attrs.get("material", report.get("material", "unknown")),
                    "shape": attrs.get("shape", report.get("shape", "unknown")),
                },
            )
            detective_agent.find_matches_for_report(updated or report, actor_uid)
        return result

    if report_id:
        report = store.get_report(report_id)
        if not report:
            raise ValueError("Report not found.")
        if report["uid"] != actor_uid:
            raise PermissionError("Only the report owner may retry matching.")
        matches = detective_agent.find_matches_for_report(report, actor_uid)
        return {"ok": True, "matches_count": len(matches)}

    raise ValueError("Unsupported retry action.")
