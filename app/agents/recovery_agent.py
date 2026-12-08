"""Agent 4 — Recovery Agent: Atomic pickup coordination and dual-party handover completion."""

from __future__ import annotations

from typing import Any

from app.schemas import SAFE_CAMPUS_LOCATIONS
from app.services.firestore_service import RecoveryConflictError, store, utc_now_iso


def initialize_recovery(match: dict[str, Any]) -> dict[str, Any]:
    """Activate Recovery Agent only after verification and finder approval."""
    verif = store.get_verification(match["match_id"])
    if not verif or verif.get("status") != "approved":
        raise PermissionError("Finder approval is required before initiating recovery.")

    existing = store.get_recovery(match["match_id"])
    if existing:
        return existing

    now = utc_now_iso()
    recovery_doc = {
        "match_id": match["match_id"],
        "lost_report_id": match["lost_report_id"],
        "found_report_id": match["found_report_id"],
        "claimant_uid": match["lost_uid"],
        "finder_uid": match["found_uid"],
        "item_name": (match.get("found_summary") or {}).get("item_name") or "Matched Item",
        "lost_case_ref": match.get("lost_case_ref", ""),
        "found_case_ref": match.get("found_case_ref", ""),
        "status": "awaiting_pickup_proposal",
        "pickup_location": SAFE_CAMPUS_LOCATIONS[0],
        "pickup_date": "",
        "pickup_time": "",
        "pickup_notes": "",
        "proposed_by_uid": "",
        "pickup_accepted_by_uid": "",
        "owner_confirmed": False,
        "finder_confirmed": False,
        "timeline": [
            {"step": "match_discovered", "label": "Match Discovered", "timestamp": match.get("created_at", now)},
            {"step": "ownership_verified", "label": "Ownership Verified", "timestamp": verif.get("updated_at", now)},
            {"step": "finder_approved", "label": "Finder Approved Claim", "timestamp": now},
        ],
        "completed_at": "",
        "created_at": now,
        "updated_at": now,
    }
    created = store.create_recovery_tx(recovery_doc)
    store.log_agent_event(
        "recovery",
        "recovery_initialized",
        "success",
        f"Locked items and opened safe pickup workflow for match {match['match_id']}.",
        match_id=match["match_id"],
    )
    return created


def propose_pickup(
    match_id: str,
    actor_uid: str,
    pickup_location: str,
    pickup_date: str,
    pickup_time: str,
    notes: str = "",
) -> dict[str, Any]:
    """Propose a safe public campus pickup location and schedule."""
    rec = store.get_recovery(match_id)
    if not rec:
        raise ValueError("Recovery record not found.")
    if actor_uid not in (rec["claimant_uid"], rec["finder_uid"]):
        raise PermissionError("Unauthorized party.")
    if rec.get("status") == "recovered":
        raise RecoveryConflictError("Recovery is already completed.")

    now = utc_now_iso()
    timeline = list(rec.get("timeline") or [])
    timeline.append(
        {
            "step": "pickup_proposed",
            "label": f"Pickup Proposed ({pickup_location})",
            "timestamp": now,
        }
    )

    updated = store.update_recovery(
        match_id,
        {
            "pickup_location": pickup_location,
            "pickup_date": pickup_date,
            "pickup_time": pickup_time,
            "pickup_notes": notes,
            "proposed_by_uid": actor_uid,
            "pickup_accepted_by_uid": "",
            "status": "pickup_proposed",
            "timeline": timeline,
        },
    )

    other_uid = rec["finder_uid"] if actor_uid == rec["claimant_uid"] else rec["claimant_uid"]
    store.create_notification(
        uid=other_uid,
        notif_type="pickup_proposed",
        title="Campus Pickup Proposed",
        message=f"Pickup proposed at {pickup_location} on {pickup_date} at {pickup_time}.",
        link=f"/recovery/{match_id}",
        dedupe_key=f"pickup_prop:{match_id}:{pickup_date}:{pickup_time}:{pickup_location}",
    )
    store.log_agent_event(
        "recovery",
        "pickup_proposed",
        "success",
        f"Pickup proposed at {pickup_location} ({pickup_date} {pickup_time}).",
        match_id=match_id,
    )
    return updated


def accept_pickup(match_id: str, actor_uid: str) -> dict[str, Any]:
    """Counterparty accepts the proposed campus pickup schedule."""
    rec = store.get_recovery(match_id)
    if not rec:
        raise ValueError("Recovery record not found.")
    if actor_uid not in (rec["claimant_uid"], rec["finder_uid"]):
        raise PermissionError("Unauthorized party.")
    if not rec.get("proposed_by_uid"):
        raise ValueError("No pickup proposal exists yet.")
    if actor_uid == rec.get("proposed_by_uid"):
        raise PermissionError("The counterparty must accept the proposed pickup.")

    now = utc_now_iso()
    timeline = list(rec.get("timeline") or [])
    if not any(t.get("step") == "pickup_accepted" for t in timeline):
        timeline.append({"step": "pickup_accepted", "label": "Pickup Schedule Accepted", "timestamp": now})

    updated = store.update_recovery(
        match_id,
        {
            "pickup_accepted_by_uid": actor_uid,
            "status": "pickup_accepted",
            "timeline": timeline,
        },
    )
    other_uid = rec["proposed_by_uid"]
    store.create_notification(
        uid=other_uid,
        notif_type="pickup_accepted",
        title="Pickup Time Accepted",
        message=f"Pickup confirmed for {rec['pickup_location']} on {rec['pickup_date']} at {rec['pickup_time']}.",
        link=f"/recovery/{match_id}",
        dedupe_key=f"pickup_acc:{match_id}",
    )
    store.log_agent_event(
        "recovery",
        "pickup_accepted",
        "success",
        f"Pickup accepted for match {match_id}. Ready for dual handover confirmation.",
        match_id=match_id,
    )
    return updated


def confirm_handover(match_id: str, actor_uid: str) -> dict[str, Any]:
    """Record owner or finder handover confirmation atomically; mark recovered only when both confirm."""
    rec = store.confirm_handover_tx(match_id, actor_uid)
    if rec.get("status") == "recovered":
        for uid in (rec["claimant_uid"], rec["finder_uid"]):
            store.create_notification(
                uid=uid,
                notif_type="case_closed",
                title="CASE CLOSED — Item Recovered!",
                message=f"Both parties confirmed handover for {rec.get('item_name', 'item')}. Story complete!",
                link=f"/recovery/{match_id}",
                dedupe_key=f"recovered:{match_id}",
            )
        store.log_agent_event(
            "recovery",
            "case_closed",
            "success",
            f"Both parties confirmed handover for match {match_id}. Reports marked recovered.",
            match_id=match_id,
        )
    else:
        other_uid = rec["finder_uid"] if actor_uid == rec["claimant_uid"] else rec["claimant_uid"]
        store.create_notification(
            uid=other_uid,
            notif_type="handover_waiting",
            title="Handover Confirmation Needed",
            message="The other party confirmed handover. Confirm your side to close the case.",
            link=f"/recovery/{match_id}",
            dedupe_key=f"handover_wait:{match_id}:{actor_uid}",
        )
        store.log_agent_event(
            "recovery",
            "handover_partial",
            "success",
            f"Recorded one-party handover confirmation for match {match_id}; awaiting counterparty.",
            match_id=match_id,
        )
    return rec
