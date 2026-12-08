"""Agent 3 — Verification Agent: Deterministic private ownership challenges without exposing answers."""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

from app.services.firestore_service import store, utc_now_iso

MAX_VERIFICATION_ATTEMPTS = 3

_STOPWORDS = {
    "the", "a", "an", "and", "or", "is", "are", "was", "were", "with", "on", "in", "at", "of", "to", "for",
    "it", "has", "have", "had", "my", "its", "there", "inside", "outside", "under", "side",
}


def _extract_keywords(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    return [w for w in words if len(w) >= 3 and w not in _STOPWORDS]


def _local_answer_similarity(user_answer: str, expected_text: str, expected_keywords: list[str]) -> float:
    """Compare claimant answer locally against private evidence without calling external AI."""
    ans_norm = re.sub(r"\s+", " ", (user_answer or "").strip().lower())
    exp_norm = re.sub(r"\s+", " ", (expected_text or "").strip().lower())
    if not ans_norm:
        return 0.0
    if not exp_norm:
        # When finder supplied no concrete expected phrase, mark ambiguous for finder review
        return 0.5

    if ans_norm == exp_norm or exp_norm in ans_norm or ans_norm in exp_norm:
        return 1.0

    ans_kw = set(_extract_keywords(ans_norm))
    exp_kw = set(expected_keywords or _extract_keywords(exp_norm))
    kw_overlap = (len(ans_kw & exp_kw) / max(1, len(exp_kw))) if exp_kw else 0.0
    seq_ratio = SequenceMatcher(None, ans_norm, exp_norm).ratio()
    return round(max(kw_overlap, 0.7 * kw_overlap + 0.3 * seq_ratio), 3)


def _build_safe_questions(
    lost_report: dict[str, Any],
    found_report: dict[str, Any],
    found_private: dict[str, Any],
    lost_private: dict[str, Any],
) -> list[dict[str, Any]]:
    """Build safe ownership challenge questions that never leak private answers."""
    category = found_report.get("category") or lost_report.get("category") or "item"
    item_name = found_report.get("item_name") or lost_report.get("item_name") or "item"
    found_secret = (found_private.get("private_details") or "").strip()
    lost_secret = (lost_private.get("private_details") or "").strip()
    hint = (found_private.get("private_question_hint") or "").strip()

    questions: list[dict[str, Any]] = []

    # Q1: Safe template referencing unique mark / sticker / contents
    q1_prompt = (
        hint
        if (hint and not any(tok in hint.lower() for tok in _extract_keywords(found_secret)[:2]))
        else f"What unique mark, sticker, engraving, or hidden detail identifies this {category}?"
    )
    questions.append(
        {
            "id": "q1",
            "prompt": q1_prompt,
            "expected_norm": found_secret.lower(),
            "expected_keywords": _extract_keywords(found_secret),
            "requires_finder_review": not bool(found_secret),
        }
    )

    # Q2: Accessory / internal contents / secondary visual detail
    brand_val = found_report.get("brand", "")
    q2_expected = f"{brand_val} {found_secret}".strip()
    questions.append(
        {
            "id": "q2",
            "prompt": f"What case, accessory, tag, or specific item was attached to or inside the {item_name}?",
            "expected_norm": q2_expected.lower() if found_secret else "",
            "expected_keywords": _extract_keywords(found_secret + " " + lost_secret),
            "requires_finder_review": not bool(found_secret),
        }
    )

    # Q3: Circumstance / last seen location verification
    loc_val = lost_report.get("location") or found_report.get("location") or ""
    questions.append(
        {
            "id": "q3",
            "prompt": "Briefly confirm where and roughly when you last used the item before losing it.",
            "expected_norm": (lost_report.get("location") or "").lower(),
            "expected_keywords": _extract_keywords(f"{loc_val} {lost_report.get('event_date', '')}"),
            "requires_finder_review": False,
        }
    )
    return questions


def sanitize_verification_for_client(verif: dict[str, Any], viewer_uid: str) -> dict[str, Any]:
    """Strip expected answers and private keywords before returning verification data to clients."""
    is_finder = viewer_uid == verif.get("finder_uid")
    safe_questions = [{"id": q["id"], "prompt": q["prompt"]} for q in (verif.get("questions") or [])]

    safe_answers = []
    for a in verif.get("answers") or []:
        entry = {
            "question_id": a.get("question_id"),
            "prompt": a.get("prompt"),
            "submitted_at": a.get("submitted_at"),
            "outcome": a.get("outcome"),
        }
        # Finder needs to see the claimant's submitted answer to approve/reject,
        # while NEVER exposing finder's own raw secret answers to the claimant.
        if is_finder or viewer_uid == verif.get("claimant_uid"):
            entry["answer"] = a.get("answer")
        safe_answers.append(entry)

    return {
        "match_id": verif["match_id"],
        "lost_report_id": verif["lost_report_id"],
        "found_report_id": verif["found_report_id"],
        "claimant_uid": verif["claimant_uid"],
        "finder_uid": verif["finder_uid"],
        "questions": safe_questions,
        "current_index": verif.get("current_index", 0),
        "attempts_used": verif.get("attempts_used", 0),
        "max_attempts": verif.get("max_attempts", MAX_VERIFICATION_ATTEMPTS),
        "answers": safe_answers,
        "status": verif.get("status", "in_progress"),
        "finder_decision": verif.get("finder_decision", ""),
        "finder_note": verif.get("finder_note", ""),
        "viewer_role": "finder" if is_finder else "claimant",
        "updated_at": verif.get("updated_at"),
    }


def start_or_get_verification(match: dict[str, Any], actor_uid: str) -> dict[str, Any]:
    """Initialize an ownership verification audit session for a match if not already started."""
    if actor_uid not in (match["lost_uid"], match["found_uid"]):
        raise PermissionError("Unauthorized access to match verification.")

    existing = store.get_verification(match["match_id"])
    if existing:
        return existing

    lost_report = store.get_report(match["lost_report_id"]) or {}
    found_report = store.get_report(match["found_report_id"]) or {}
    found_private = store.get_private_report(match["found_report_id"]) or {}
    lost_private = store.get_private_report(match["lost_report_id"]) or {}

    questions = _build_safe_questions(lost_report, found_report, found_private, lost_private)
    now = utc_now_iso()
    verif_doc = {
        "match_id": match["match_id"],
        "lost_report_id": match["lost_report_id"],
        "found_report_id": match["found_report_id"],
        "claimant_uid": match["lost_uid"],
        "finder_uid": match["found_uid"],
        "questions": questions,
        "current_index": 0,
        "attempts_used": 0,
        "max_attempts": MAX_VERIFICATION_ATTEMPTS,
        "answers": [],
        "status": "in_progress",
        "finder_decision": "",
        "finder_note": "",
        "created_at": now,
        "updated_at": now,
    }
    store.set_verification(match["match_id"], verif_doc)
    store.update_match(match["match_id"], {"status": "verification_pending"})
    store.log_agent_event(
        "verification",
        "challenge_initialized",
        "success",
        f"Prepared {len(questions)} safe ownership verification questions for match {match['match_id']}.",
        match_id=match["match_id"],
    )
    return verif_doc


def submit_verification_answer(match: dict[str, Any], claimant_uid: str, answer_text: str) -> dict[str, Any]:
    """Evaluate one ownership challenge answer locally without exposing expected answers."""
    if claimant_uid != match["lost_uid"]:
        raise PermissionError("Only the lost-item claimant may submit verification answers.")

    verif = start_or_get_verification(match, claimant_uid)
    if verif["attempts_used"] >= verif["max_attempts"]:
        raise ValueError("Maximum verification attempts reached. Submit for finder review or close.")
    if verif["status"] in ("approved", "rejected", "failed"):
        raise ValueError(f"Verification is already finalized ({verif['status']}).")

    questions = verif["questions"]
    idx = min(verif.get("current_index", 0), len(questions) - 1)
    q = questions[idx]

    sim = _local_answer_similarity(
        answer_text,
        q.get("expected_norm", ""),
        q.get("expected_keywords", []),
    )

    if q.get("requires_finder_review") and sim == 0.5:
        outcome = "ambiguous"
    elif sim >= 0.55:
        outcome = "matched"
    elif sim >= 0.30:
        outcome = "ambiguous"
    else:
        outcome = "mismatch"

    answers = list(verif.get("answers") or [])
    answers.append(
        {
            "question_id": q["id"],
            "prompt": q["prompt"],
            "answer": answer_text,
            "similarity": sim,
            "outcome": outcome,
            "submitted_at": utc_now_iso(),
        }
    )

    attempts_used = verif["attempts_used"] + 1
    next_index = idx + 1

    # Determine updated state
    if next_index >= len(questions) or attempts_used >= verif["max_attempts"]:
        matched_count = sum(1 for a in answers if a["outcome"] == "matched")
        ambig_count = sum(1 for a in answers if a["outcome"] == "ambiguous")
        if matched_count >= 2 or (matched_count >= 1 and ambig_count >= 1):
            new_status = "passed_pending_finder_approval"
        elif ambig_count >= 1 or matched_count >= 1:
            new_status = "finder_review"
        else:
            new_status = "failed"
    else:
        new_status = "in_progress"

    updated = store.update_verification(
        match["match_id"],
        {
            "answers": answers,
            "current_index": min(next_index, len(questions) - 1),
            "attempts_used": attempts_used,
            "status": new_status,
        },
    )

    if new_status in ("passed_pending_finder_approval", "finder_review"):
        store.update_match(match["match_id"], {"status": "finder_review"})
        store.create_notification(
            uid=match["found_uid"],
            notif_type="finder_approval_required",
            title="Finder Approval Required",
            message=f"Claimant completed verification for {match.get('found_case_ref', 'your found item')}. Review and approve/reject.",
            link=f"/verify/{match['match_id']}",
            dedupe_key=f"finder_review:{match['match_id']}:{attempts_used}",
        )
        store.create_notification(
            uid=match["lost_uid"],
            notif_type="verification_completed",
            title="Verification Submitted — Awaiting Finder Approval",
            message="Your ownership answers are submitted. The finder must approve the claim before pickup.",
            link=f"/verify/{match['match_id']}",
            dedupe_key=f"verif_done:{match['match_id']}:{attempts_used}",
        )
    elif new_status == "failed":
        store.create_notification(
            uid=match["lost_uid"],
            notif_type="verification_failed",
            title="Verification Unsuccessful",
            message="Verification attempts did not match private details. You may request manual finder review.",
            link=f"/verify/{match['match_id']}",
            dedupe_key=f"verif_failed:{match['match_id']}",
        )

    store.log_agent_event(
        "verification",
        "answer_evaluated",
        "success",
        f"Evaluated verification answer {attempts_used}/{verif['max_attempts']} locally -> status={new_status}.",
        match_id=match["match_id"],
    )
    return updated


def escalate_to_finder_review(match: dict[str, Any], claimant_uid: str) -> dict[str, Any]:
    """Allow claimant to explicitly request manual finder review."""
    if claimant_uid != match["lost_uid"]:
        raise PermissionError("Only the claimant may request finder review.")
    verif = start_or_get_verification(match, claimant_uid)
    if verif["status"] in ("approved", "rejected"):
        return verif
    updated = store.update_verification(match["match_id"], {"status": "finder_review"})
    store.update_match(match["match_id"], {"status": "finder_review"})
    store.create_notification(
        uid=match["found_uid"],
        notif_type="finder_approval_required",
        title="Manual Finder Review Requested",
        message=f"Claimant requested manual finder approval for {match.get('found_case_ref', 'item')}.",
        link=f"/verify/{match['match_id']}",
        dedupe_key=f"manual_review:{match['match_id']}",
    )
    store.log_agent_event(
        "verification",
        "manual_review_requested",
        "success",
        f"Escalated match {match['match_id']} to manual finder review.",
        match_id=match["match_id"],
    )
    return updated


def finder_decide_claim(match: dict[str, Any], finder_uid: str, decision: str, note: str = "") -> dict[str, Any]:
    """Finder approves or rejects claim; approval is mandatory before Recovery Agent can start."""
    if finder_uid != match["found_uid"]:
        raise PermissionError("Only the finder may approve or reject this claim.")

    verif = start_or_get_verification(match, finder_uid)
    if decision == "approve":
        updated = store.update_verification(
            match["match_id"],
            {"status": "approved", "finder_decision": "approved", "finder_note": note},
        )
        store.create_notification(
            uid=match["lost_uid"],
            notif_type="claim_approved",
            title="Finder Approved Your Claim!",
            message="The finder approved your ownership verification. Proceed to schedule safe campus pickup.",
            link=f"/recovery/{match['match_id']}",
            dedupe_key=f"claim_approved:{match['match_id']}",
        )
        store.log_agent_event(
            "verification",
            "finder_approved",
            "success",
            f"Finder approved ownership for match {match['match_id']}. Triggering Recovery Agent.",
            match_id=match["match_id"],
        )
        return updated

    updated = store.update_verification(
        match["match_id"],
        {"status": "rejected", "finder_decision": "rejected", "finder_note": note},
    )
    store.update_match(match["match_id"], {"status": "rejected"})
    store.create_notification(
        uid=match["lost_uid"],
        notif_type="claim_rejected",
        title="Claim Rejected by Finder",
        message=f"The finder could not confirm ownership for {match.get('found_case_ref', 'item')}.",
        link=f"/matches/{match['match_id']}",
        dedupe_key=f"claim_rejected:{match['match_id']}",
    )
    store.log_agent_event(
        "verification",
        "finder_rejected",
        "success",
        f"Finder rejected ownership claim for match {match['match_id']}.",
        match_id=match["match_id"],
    )
    return updated
