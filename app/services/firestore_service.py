"""Google Cloud Firestore persistence layer with private-data isolation and atomic transactions."""

from __future__ import annotations

import json
import logging
import os
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from app.config import Config
from app.extensions import get_firestore_client

logger = logging.getLogger(__name__)


class DatabaseUnavailableError(RuntimeError):
    """Raised when Firestore cannot be reached in live mode."""


class RecoveryConflictError(ValueError):
    """Raised when an item is already claimed/recovered by another match."""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def today_utc_str() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class FirestoreStore:
    """Production Google Cloud Firestore data access layer."""

    def _db(self):
        client = get_firestore_client()
        if client is None:
            raise DatabaseUnavailableError(
                "Google Cloud Firestore is not configured or unreachable. Check GOOGLE_CLOUD_PROJECT and ADC."
            )
        return client

    def upsert_user(self, uid: str, claims: dict[str, Any]) -> dict[str, Any]:
        db = self._db()
        ref = db.collection("users").document(uid)
        snap = ref.get()
        now = utc_now_iso()
        provider = (claims.get("firebase") or {}).get("sign_in_provider", "anonymous")
        if snap.exists:
            ref.update({"last_seen_at": now})
            data = snap.to_dict() or {}
            data["last_seen_at"] = now
            return data
        payload = {
            "uid": uid,
            "provider": provider,
            "is_anonymous": provider == "anonymous",
            "created_at": now,
            "last_seen_at": now,
        }
        ref.set(payload)
        return payload

    # --- Reports & Private Details & Images ---

    def create_report(
        self,
        report_doc: dict[str, Any],
        private_doc: Optional[dict[str, Any]] = None,
        image_doc: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        db = self._db()
        report_id = report_doc["report_id"]
        batch = db.batch()
        batch.set(db.collection("reports").document(report_id), report_doc)
        if private_doc:
            batch.set(db.collection("private_reports").document(report_id), private_doc)
        if image_doc:
            batch.set(db.collection("report_images").document(report_id), image_doc)
        batch.commit()
        return report_doc

    def get_report(self, report_id: str) -> Optional[dict[str, Any]]:
        snap = self._db().collection("reports").document(report_id).get()
        return snap.to_dict() if snap.exists else None

    def get_private_report(self, report_id: str) -> Optional[dict[str, Any]]:
        snap = self._db().collection("private_reports").document(report_id).get()
        return snap.to_dict() if snap.exists else None

    def get_report_image(self, report_id: str) -> Optional[dict[str, Any]]:
        snap = self._db().collection("report_images").document(report_id).get()
        return snap.to_dict() if snap.exists else None

    def update_report(self, report_id: str, updates: dict[str, Any]) -> Optional[dict[str, Any]]:
        ref = self._db().collection("reports").document(report_id)
        snap = ref.get()
        if not snap.exists:
            return None
        updates["updated_at"] = utc_now_iso()
        ref.update(updates)
        merged = snap.to_dict() or {}
        merged.update(updates)
        return merged

    def list_user_reports(self, uid: str, limit: int = 50) -> list[dict[str, Any]]:
        from google.cloud import firestore

        query = (
            self._db()
            .collection("reports")
            .where("uid", "==", uid)
            .order_by("created_at", direction=firestore.Query.DESCENDING)
            .limit(limit)
        )
        return [doc.to_dict() for doc in query.stream()]

    def list_candidate_reports(
        self, opposite_type: str, exclude_uid: str, limit: int = 30
    ) -> list[dict[str, Any]]:
        from google.cloud import firestore

        query = (
            self._db()
            .collection("reports")
            .where("report_type", "==", opposite_type)
            .order_by("created_at", direction=firestore.Query.DESCENDING)
            .limit(limit)
        )
        results = []
        for doc in query.stream():
            data = doc.to_dict()
            if not data:
                continue
            if data.get("uid") == exclude_uid:
                continue
            if data.get("status") in ("closed", "recovered"):
                continue
            results.append(data)
        return results

    def get_dashboard_stats(self, uid: str) -> dict[str, int]:
        """Compute live database-backed statistics without hardcoded numbers."""
        db = self._db()
        reports = [doc.to_dict() for doc in db.collection("reports").limit(200).stream()]
        active_lost = sum(
            1 for r in reports if r.get("report_type") == "lost" and r.get("status") not in ("closed", "recovered")
        )
        active_found = sum(
            1 for r in reports if r.get("report_type") == "found" and r.get("status") not in ("closed", "recovered")
        )
        recovered = sum(1 for r in reports if r.get("status") == "recovered")

        user_matches = self.list_user_matches(uid, limit=100)
        pending_verifs = sum(
            1 for m in user_matches if m.get("status") in ("potential_match", "verification_pending", "finder_review")
        )
        return {
            "active_lost": active_lost,
            "active_found": active_found,
            "potential_matches": len(user_matches),
            "pending_verifications": pending_verifs,
            "recovered_items": recovered,
        }

    # --- Vision Cache & AI Usage Limits ---

    def get_vision_cache(self, sha256_hex: str) -> Optional[dict[str, Any]]:
        if not sha256_hex:
            return None
        snap = self._db().collection("vision_cache").document(sha256_hex).get()
        return snap.to_dict() if snap.exists else None

    def set_vision_cache(self, sha256_hex: str, result: dict[str, Any], model: str) -> None:
        if not sha256_hex:
            return
        self._db().collection("vision_cache").document(sha256_hex).set(
            {
                "sha256": sha256_hex,
                "result": result,
                "model": model,
                "created_at": utc_now_iso(),
            }
        )

    def check_and_increment_ai_usage(self, uid: str) -> tuple[bool, str]:
        """Atomically enforce per-user and global daily Gemini call limits."""
        from google.cloud import firestore

        db = self._db()
        day = today_utc_str()
        user_ref = db.collection("ai_usage_limits").document(f"user_{uid}_{day}")
        global_ref = db.collection("ai_usage_limits").document(f"global_{day}")

        @firestore.transactional
        def _tx(transaction):
            u_snap = user_ref.get(transaction=transaction)
            g_snap = global_ref.get(transaction=transaction)
            u_count = (u_snap.to_dict() or {}).get("count", 0) if u_snap.exists else 0
            g_count = (g_snap.to_dict() or {}).get("count", 0) if g_snap.exists else 0

            if u_count >= Config.DAILY_AI_LIMIT_PER_USER:
                return False, f"Daily per-user AI quota ({Config.DAILY_AI_LIMIT_PER_USER}) reached."
            if g_count >= Config.DAILY_AI_LIMIT_GLOBAL:
                return False, "Application daily AI quota reached; deterministic fallback active."

            now = utc_now_iso()
            transaction.set(user_ref, {"key": f"user:{uid}", "date": day, "count": u_count + 1, "updated_at": now})
            transaction.set(global_ref, {"key": "global", "date": day, "count": g_count + 1, "updated_at": now})
            return True, ""

        transaction = db.transaction()
        return _tx(transaction)

    # --- Matches ---

    def upsert_match(self, match_doc: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        """Persist match deduplicated by match_key. Returns (doc, created_new)."""
        db = self._db()
        match_key = match_doc["match_key"]
        existing = list(db.collection("matches").where("match_key", "==", match_key).limit(1).stream())
        if existing:
            cur = existing[0].to_dict() or {}
            # Preserve ongoing verification/recovery status if already progressed
            if cur.get("status") not in (None, "potential_match"):
                return cur, False
            match_id = cur["match_id"]
            updates = {
                "score": match_doc["score"],
                "score_tier": match_doc["score_tier"],
                "breakdown": match_doc["breakdown"],
                "matching_evidence": match_doc["matching_evidence"],
                "contradictory_evidence": match_doc["contradictory_evidence"],
                "missing_evidence": match_doc["missing_evidence"],
                "explanation": match_doc["explanation"],
                "analysis_mode": match_doc["analysis_mode"],
                "updated_at": utc_now_iso(),
            }
            db.collection("matches").document(match_id).update(updates)
            cur.update(updates)
            return cur, False

        db.collection("matches").document(match_doc["match_id"]).set(match_doc)
        return match_doc, True

    def get_match(self, match_id: str) -> Optional[dict[str, Any]]:
        snap = self._db().collection("matches").document(match_id).get()
        return snap.to_dict() if snap.exists else None

    def update_match(self, match_id: str, updates: dict[str, Any]) -> Optional[dict[str, Any]]:
        ref = self._db().collection("matches").document(match_id)
        snap = ref.get()
        if not snap.exists:
            return None
        updates["updated_at"] = utc_now_iso()
        ref.update(updates)
        cur = snap.to_dict() or {}
        cur.update(updates)
        return cur

    def list_user_matches(self, uid: str, limit: int = 50) -> list[dict[str, Any]]:
        db = self._db()
        lost_q = db.collection("matches").where("lost_uid", "==", uid).limit(limit).stream()
        found_q = db.collection("matches").where("found_uid", "==", uid).limit(limit).stream()
        by_id: dict[str, dict[str, Any]] = {}
        for d in lost_q:
            data = d.to_dict()
            if data:
                by_id[data["match_id"]] = data
        for d in found_q:
            data = d.to_dict()
            if data:
                by_id[data["match_id"]] = data
        items = list(by_id.values())
        items.sort(key=lambda x: x.get("updated_at", x.get("created_at", "")), reverse=True)
        return items[:limit]

    # --- Verifications ---

    def get_verification(self, match_id: str) -> Optional[dict[str, Any]]:
        snap = self._db().collection("verifications").document(match_id).get()
        return snap.to_dict() if snap.exists else None

    def set_verification(self, match_id: str, doc: dict[str, Any]) -> dict[str, Any]:
        self._db().collection("verifications").document(match_id).set(doc)
        return doc

    def update_verification(self, match_id: str, updates: dict[str, Any]) -> Optional[dict[str, Any]]:
        ref = self._db().collection("verifications").document(match_id)
        snap = ref.get()
        if not snap.exists:
            return None
        updates["updated_at"] = utc_now_iso()
        ref.update(updates)
        cur = snap.to_dict() or {}
        cur.update(updates)
        return cur

    # --- Recoveries (Atomic Locking) ---

    def get_recovery(self, match_id: str) -> Optional[dict[str, Any]]:
        snap = self._db().collection("recoveries").document(match_id).get()
        return snap.to_dict() if snap.exists else None

    def create_recovery_tx(self, recovery_doc: dict[str, Any]) -> dict[str, Any]:
        """Atomically lock both lost and found reports to this recovery so no duplicate claim succeeds."""
        from google.cloud import firestore

        db = self._db()
        match_id = recovery_doc["match_id"]
        lost_ref = db.collection("reports").document(recovery_doc["lost_report_id"])
        found_ref = db.collection("reports").document(recovery_doc["found_report_id"])
        rec_ref = db.collection("recoveries").document(match_id)
        match_ref = db.collection("matches").document(match_id)

        @firestore.transactional
        def _tx(transaction):
            lost_snap = lost_ref.get(transaction=transaction)
            found_snap = found_ref.get(transaction=transaction)
            rec_snap = rec_ref.get(transaction=transaction)
            if rec_snap.exists:
                return rec_snap.to_dict()

            lost_data = lost_snap.to_dict() or {}
            found_data = found_snap.to_dict() or {}
            for label, rdata in (("Lost", lost_data), ("Found", found_data)):
                if rdata.get("status") == "recovered":
                    raise RecoveryConflictError(f"{label} item is already recovered.")
                lock = rdata.get("recovered_match_id")
                if lock and lock != match_id:
                    raise RecoveryConflictError(f"{label} item is already locked by another recovery.")

            now = utc_now_iso()
            transaction.set(rec_ref, recovery_doc)
            transaction.update(
                lost_ref, {"status": "recovery_in_progress", "recovered_match_id": match_id, "updated_at": now}
            )
            transaction.update(
                found_ref, {"status": "recovery_in_progress", "recovered_match_id": match_id, "updated_at": now}
            )
            transaction.update(match_ref, {"status": "recovery_in_progress", "updated_at": now})
            return recovery_doc

        return _tx(db.transaction())

    def update_recovery(self, match_id: str, updates: dict[str, Any]) -> Optional[dict[str, Any]]:
        ref = self._db().collection("recoveries").document(match_id)
        snap = ref.get()
        if not snap.exists:
            return None
        updates["updated_at"] = utc_now_iso()
        ref.update(updates)
        cur = snap.to_dict() or {}
        cur.update(updates)
        return cur

    def confirm_handover_tx(self, match_id: str, actor_uid: str) -> dict[str, Any]:
        """Atomically record owner/finder handover confirmation and finalize recovery if both confirmed."""
        from google.cloud import firestore

        db = self._db()
        rec_ref = db.collection("recoveries").document(match_id)
        match_ref = db.collection("matches").document(match_id)

        @firestore.transactional
        def _tx(transaction):
            rec_snap = rec_ref.get(transaction=transaction)
            if not rec_snap.exists:
                raise ValueError("Recovery record not found.")
            rec = rec_snap.to_dict() or {}
            lost_ref = db.collection("reports").document(rec["lost_report_id"])
            found_ref = db.collection("reports").document(rec["found_report_id"])
            lost_snap = lost_ref.get(transaction=transaction)
            found_snap = found_ref.get(transaction=transaction)

            if rec.get("status") == "recovered":
                return rec

            if actor_uid == rec["claimant_uid"]:
                rec["owner_confirmed"] = True
            elif actor_uid == rec["finder_uid"]:
                rec["finder_confirmed"] = True
            else:
                raise PermissionError("User is not a party to this recovery.")

            now = utc_now_iso()
            timeline = list(rec.get("timeline") or [])
            role_label = "Owner" if actor_uid == rec["claimant_uid"] else "Finder"
            if not any(t.get("step") == f"{role_label.lower()}_confirmed" for t in timeline):
                timeline.append(
                    {
                        "step": f"{role_label.lower()}_confirmed",
                        "label": f"{role_label} Handover Confirmed",
                        "timestamp": now,
                    }
                )

            both_confirmed = bool(rec.get("owner_confirmed") and rec.get("finder_confirmed"))
            if both_confirmed:
                lost_data = lost_snap.to_dict() or {}
                found_data = found_snap.to_dict() or {}
                if lost_data.get("status") == "recovered" or found_data.get("status") == "recovered":
                    raise RecoveryConflictError("One of the items has already been recovered.")
                rec["status"] = "recovered"
                rec["completed_at"] = now
                timeline.append({"step": "recovered", "label": "Case Closed — Item Recovered", "timestamp": now})
                transaction.update(lost_ref, {"status": "recovered", "updated_at": now})
                transaction.update(found_ref, {"status": "recovered", "updated_at": now})
                transaction.update(match_ref, {"status": "recovered", "updated_at": now})
            else:
                rec["status"] = "handover_pending"

            rec["timeline"] = timeline
            rec["updated_at"] = now
            transaction.set(rec_ref, rec)
            return rec

        return _tx(db.transaction())

    # --- Notifications (Deduplicated) ---

    def create_notification(
        self,
        uid: str,
        notif_type: str,
        title: str,
        message: str,
        link: str,
        dedupe_key: str,
    ) -> tuple[dict[str, Any], bool]:
        db = self._db()
        existing = list(
            db.collection("notifications")
            .where("uid", "==", uid)
            .where("dedupe_key", "==", dedupe_key)
            .limit(1)
            .stream()
        )
        if existing:
            return existing[0].to_dict() or {}, False

        notif_id = uuid.uuid4().hex[:16]
        doc = {
            "notification_id": notif_id,
            "uid": uid,
            "type": notif_type,
            "title": title,
            "message": message,
            "link": link,
            "dedupe_key": dedupe_key,
            "read": False,
            "created_at": utc_now_iso(),
        }
        db.collection("notifications").document(notif_id).set(doc)
        return doc, True

    def list_notifications(self, uid: str, limit: int = 40) -> list[dict[str, Any]]:
        from google.cloud import firestore

        query = (
            self._db()
            .collection("notifications")
            .where("uid", "==", uid)
            .order_by("created_at", direction=firestore.Query.DESCENDING)
            .limit(limit)
        )
        return [doc.to_dict() for doc in query.stream()]

    def mark_notification_read(self, uid: str, notification_id: str) -> bool:
        ref = self._db().collection("notifications").document(notification_id)
        snap = ref.get()
        if not snap.exists:
            return False
        data = snap.to_dict() or {}
        if data.get("uid") != uid:
            raise PermissionError("Cannot modify another user's notification.")
        ref.update({"read": True})
        return True

    def mark_all_notifications_read(self, uid: str) -> int:
        db = self._db()
        docs = list(db.collection("notifications").where("uid", "==", uid).where("read", "==", False).limit(100).stream())
        if not docs:
            return 0
        batch = db.batch()
        for doc in docs:
            batch.update(doc.reference, {"read": True})
        batch.commit()
        return len(docs)

    # --- Agent Logs ---

    def log_agent_event(
        self,
        agent_name: str,
        event_type: str,
        status: str,
        summary: str,
        report_id: str = "",
        match_id: str = "",
        retryable: bool = False,
        retry_payload: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        log_id = f"log_{uuid.uuid4().hex[:14]}"
        doc = {
            "log_id": log_id,
            "agent_name": agent_name,
            "event_type": event_type,
            "status": status,
            "summary": summary[:400],
            "report_id": report_id,
            "match_id": match_id,
            "retryable": retryable,
            "retry_payload": retry_payload or {},
            "created_at": utc_now_iso(),
        }
        self._db().collection("agent_logs").document(log_id).set(doc)
        return doc

    def get_agent_log(self, log_id: str) -> Optional[dict[str, Any]]:
        snap = self._db().collection("agent_logs").document(log_id).get()
        return snap.to_dict() if snap.exists else None

    def list_agent_logs(self, limit: int = 50) -> list[dict[str, Any]]:
        from google.cloud import firestore

        query = (
            self._db()
            .collection("agent_logs")
            .order_by("created_at", direction=firestore.Query.DESCENDING)
            .limit(limit)
        )
        return [doc.to_dict() for doc in query.stream()]


class InMemoryTestStore:
    """Thread-safe in-memory Firestore test double used exclusively under Pytest."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.collections: dict[str, dict[str, dict[str, Any]]] = {
            "users": {},
            "reports": {},
            "private_reports": {},
            "report_images": {},
            "vision_cache": {},
            "matches": {},
            "verifications": {},
            "recoveries": {},
            "notifications": {},
            "agent_logs": {},
            "ai_usage_limits": {},
        }

    def upsert_user(self, uid: str, claims: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            now = utc_now_iso()
            existing = self.collections["users"].get(uid)
            if existing:
                existing["last_seen_at"] = now
                return dict(existing)
            doc = {"uid": uid, "is_anonymous": True, "created_at": now, "last_seen_at": now}
            self.collections["users"][uid] = doc
            return dict(doc)

    def create_report(self, report_doc, private_doc=None, image_doc=None):
        with self._lock:
            rid = report_doc["report_id"]
            self.collections["reports"][rid] = dict(report_doc)
            if private_doc:
                self.collections["private_reports"][rid] = dict(private_doc)
            if image_doc:
                self.collections["report_images"][rid] = dict(image_doc)
            return dict(report_doc)

    def get_report(self, report_id):
        d = self.collections["reports"].get(report_id)
        return dict(d) if d else None

    def get_private_report(self, report_id):
        d = self.collections["private_reports"].get(report_id)
        return dict(d) if d else None

    def get_report_image(self, report_id):
        d = self.collections["report_images"].get(report_id)
        return dict(d) if d else None

    def update_report(self, report_id, updates):
        with self._lock:
            d = self.collections["reports"].get(report_id)
            if not d:
                return None
            updates["updated_at"] = utc_now_iso()
            d.update(updates)
            return dict(d)

    def list_user_reports(self, uid, limit=50):
        items = [dict(v) for v in self.collections["reports"].values() if v.get("uid") == uid]
        items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return items[:limit]

    def list_candidate_reports(self, opposite_type, exclude_uid, limit=30):
        items = [
            dict(v)
            for v in self.collections["reports"].values()
            if v.get("report_type") == opposite_type
            and v.get("uid") != exclude_uid
            and v.get("status") not in ("closed", "recovered")
        ]
        items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return items[:limit]

    def get_dashboard_stats(self, uid):
        reports = list(self.collections["reports"].values())
        user_matches = self.list_user_matches(uid)
        return {
            "active_lost": sum(1 for r in reports if r.get("report_type") == "lost" and r.get("status") not in ("closed", "recovered")),
            "active_found": sum(1 for r in reports if r.get("report_type") == "found" and r.get("status") not in ("closed", "recovered")),
            "potential_matches": len(user_matches),
            "pending_verifications": sum(1 for m in user_matches if m.get("status") in ("potential_match", "verification_pending", "finder_review")),
            "recovered_items": sum(1 for r in reports if r.get("status") == "recovered"),
        }

    def get_vision_cache(self, sha256_hex):
        d = self.collections["vision_cache"].get(sha256_hex)
        return dict(d) if d else None

    def set_vision_cache(self, sha256_hex, result, model):
        self.collections["vision_cache"][sha256_hex] = {
            "sha256": sha256_hex,
            "result": result,
            "model": model,
            "created_at": utc_now_iso(),
        }

    def check_and_increment_ai_usage(self, uid):
        with self._lock:
            day = today_utc_str()
            uk = f"user_{uid}_{day}"
            gk = f"global_{day}"
            uc = self.collections["ai_usage_limits"].get(uk, {}).get("count", 0)
            gc = self.collections["ai_usage_limits"].get(gk, {}).get("count", 0)
            if uc >= Config.DAILY_AI_LIMIT_PER_USER:
                return False, f"Daily per-user AI quota ({Config.DAILY_AI_LIMIT_PER_USER}) reached."
            if gc >= Config.DAILY_AI_LIMIT_GLOBAL:
                return False, "Application daily AI quota reached."
            self.collections["ai_usage_limits"][uk] = {"count": uc + 1}
            self.collections["ai_usage_limits"][gk] = {"count": gc + 1}
            return True, ""

    def upsert_match(self, match_doc):
        with self._lock:
            for mid, cur in self.collections["matches"].items():
                if cur.get("match_key") == match_doc["match_key"]:
                    if cur.get("status") not in (None, "potential_match"):
                        return dict(cur), False
                    cur.update(
                        {
                            "score": match_doc["score"],
                            "score_tier": match_doc["score_tier"],
                            "breakdown": match_doc["breakdown"],
                            "matching_evidence": match_doc["matching_evidence"],
                            "contradictory_evidence": match_doc["contradictory_evidence"],
                            "missing_evidence": match_doc["missing_evidence"],
                            "explanation": match_doc["explanation"],
                            "analysis_mode": match_doc["analysis_mode"],
                            "updated_at": utc_now_iso(),
                        }
                    )
                    return dict(cur), False
            self.collections["matches"][match_doc["match_id"]] = dict(match_doc)
            return dict(match_doc), True

    def get_match(self, match_id):
        d = self.collections["matches"].get(match_id)
        return dict(d) if d else None

    def update_match(self, match_id, updates):
        with self._lock:
            d = self.collections["matches"].get(match_id)
            if not d:
                return None
            updates["updated_at"] = utc_now_iso()
            d.update(updates)
            return dict(d)

    def list_user_matches(self, uid, limit=50):
        items = [
            dict(v)
            for v in self.collections["matches"].values()
            if v.get("lost_uid") == uid or v.get("found_uid") == uid
        ]
        items.sort(key=lambda x: x.get("updated_at", x.get("created_at", "")), reverse=True)
        return items[:limit]

    def get_verification(self, match_id):
        d = self.collections["verifications"].get(match_id)
        return dict(d) if d else None

    def set_verification(self, match_id, doc):
        self.collections["verifications"][match_id] = dict(doc)
        return dict(doc)

    def update_verification(self, match_id, updates):
        with self._lock:
            d = self.collections["verifications"].get(match_id)
            if not d:
                return None
            updates["updated_at"] = utc_now_iso()
            d.update(updates)
            return dict(d)

    def get_recovery(self, match_id):
        d = self.collections["recoveries"].get(match_id)
        return dict(d) if d else None

    def create_recovery_tx(self, recovery_doc):
        with self._lock:
            match_id = recovery_doc["match_id"]
            if match_id in self.collections["recoveries"]:
                return dict(self.collections["recoveries"][match_id])
            lost = self.collections["reports"].get(recovery_doc["lost_report_id"], {})
            found = self.collections["reports"].get(recovery_doc["found_report_id"], {})
            for label, r in (("Lost", lost), ("Found", found)):
                if r.get("status") == "recovered":
                    raise RecoveryConflictError(f"{label} item is already recovered.")
                lock = r.get("recovered_match_id")
                if lock and lock != match_id:
                    raise RecoveryConflictError(f"{label} item is already locked by another recovery.")
            now = utc_now_iso()
            self.collections["recoveries"][match_id] = dict(recovery_doc)
            lost.update({"status": "recovery_in_progress", "recovered_match_id": match_id, "updated_at": now})
            found.update({"status": "recovery_in_progress", "recovered_match_id": match_id, "updated_at": now})
            if match_id in self.collections["matches"]:
                self.collections["matches"][match_id].update({"status": "recovery_in_progress", "updated_at": now})
            return dict(recovery_doc)

    def update_recovery(self, match_id, updates):
        with self._lock:
            d = self.collections["recoveries"].get(match_id)
            if not d:
                return None
            updates["updated_at"] = utc_now_iso()
            d.update(updates)
            return dict(d)

    def confirm_handover_tx(self, match_id, actor_uid):
        with self._lock:
            rec = self.collections["recoveries"].get(match_id)
            if not rec:
                raise ValueError("Recovery record not found.")
            if rec.get("status") == "recovered":
                return dict(rec)
            if actor_uid == rec["claimant_uid"]:
                rec["owner_confirmed"] = True
            elif actor_uid == rec["finder_uid"]:
                rec["finder_confirmed"] = True
            else:
                raise PermissionError("User is not a party to this recovery.")
            now = utc_now_iso()
            timeline = list(rec.get("timeline") or [])
            role_label = "Owner" if actor_uid == rec["claimant_uid"] else "Finder"
            if not any(t.get("step") == f"{role_label.lower()}_confirmed" for t in timeline):
                timeline.append({"step": f"{role_label.lower()}_confirmed", "label": f"{role_label} Handover Confirmed", "timestamp": now})
            if rec.get("owner_confirmed") and rec.get("finder_confirmed"):
                lost = self.collections["reports"].get(rec["lost_report_id"], {})
                found = self.collections["reports"].get(rec["found_report_id"], {})
                if lost.get("status") == "recovered" or found.get("status") == "recovered":
                    raise RecoveryConflictError("Item already recovered.")
                rec["status"] = "recovered"
                rec["completed_at"] = now
                timeline.append({"step": "recovered", "label": "Case Closed — Item Recovered", "timestamp": now})
                lost.update({"status": "recovered", "updated_at": now})
                found.update({"status": "recovered", "updated_at": now})
                if match_id in self.collections["matches"]:
                    self.collections["matches"][match_id].update({"status": "recovered", "updated_at": now})
            else:
                rec["status"] = "handover_pending"
            rec["timeline"] = timeline
            rec["updated_at"] = now
            return dict(rec)

    def create_notification(self, uid, notif_type, title, message, link, dedupe_key):
        with self._lock:
            for n in self.collections["notifications"].values():
                if n.get("uid") == uid and n.get("dedupe_key") == dedupe_key:
                    return dict(n), False
            nid = uuid.uuid4().hex[:16]
            doc = {
                "notification_id": nid,
                "uid": uid,
                "type": notif_type,
                "title": title,
                "message": message,
                "link": link,
                "dedupe_key": dedupe_key,
                "read": False,
                "created_at": utc_now_iso(),
            }
            self.collections["notifications"][nid] = doc
            return dict(doc), True

    def list_notifications(self, uid, limit=40):
        items = [dict(v) for v in self.collections["notifications"].values() if v.get("uid") == uid]
        items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return items[:limit]

    def mark_notification_read(self, uid, notification_id):
        with self._lock:
            n = self.collections["notifications"].get(notification_id)
            if not n:
                return False
            if n.get("uid") != uid:
                raise PermissionError("Cannot modify another user's notification.")
            n["read"] = True
            return True

    def mark_all_notifications_read(self, uid):
        with self._lock:
            count = 0
            for n in self.collections["notifications"].values():
                if n.get("uid") == uid and not n.get("read"):
                    n["read"] = True
                    count += 1
            return count

    def log_agent_event(self, agent_name, event_type, status, summary, report_id="", match_id="", retryable=False, retry_payload=None):
        with self._lock:
            log_id = f"log_{uuid.uuid4().hex[:14]}"
            doc = {
                "log_id": log_id,
                "agent_name": agent_name,
                "event_type": event_type,
                "status": status,
                "summary": summary[:400],
                "report_id": report_id,
                "match_id": match_id,
                "retryable": retryable,
                "retry_payload": retry_payload or {},
                "created_at": utc_now_iso(),
            }
            self.collections["agent_logs"][log_id] = doc
            return dict(doc)

    def get_agent_log(self, log_id):
        d = self.collections["agent_logs"].get(log_id)
        return dict(d) if d else None

    def list_agent_logs(self, limit=50):
        items = [dict(v) for v in self.collections["agent_logs"].values()]
        items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return items[:limit]


class LocalJsonDevStore(InMemoryTestStore):
    """Development-only JSON-backed store (never used in production or Cloud Run)."""

    def __init__(self, path: str = ".local_dev_store.json") -> None:
        super().__init__()
        self._path = path
        self._io_lock = threading.Lock()
        self._load()

    def _load(self) -> None:
        if not os.path.exists(self._path):
            return
        try:
            with open(self._path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                for k in self.collections:
                    if isinstance(data.get(k), dict):
                        self.collections[k] = data[k]
        except Exception as exc:
            logger.warning("Could not load local dev store %s: %s", self._path, exc)

    def _save(self) -> None:
        with self._io_lock:
            tmp_path = f"{self._path}.tmp"
            with open(tmp_path, "w", encoding="utf-8") as fh:
                json.dump(self.collections, fh, indent=2)
            os.replace(tmp_path, self._path)

    def upsert_user(self, uid, claims):
        res = super().upsert_user(uid, claims)
        self._save()
        return res

    def create_report(self, report_doc, private_doc=None, image_doc=None):
        res = super().create_report(report_doc, private_doc=private_doc, image_doc=image_doc)
        self._save()
        return res

    def update_report(self, report_id, updates):
        res = super().update_report(report_id, updates)
        self._save()
        return res

    def set_vision_cache(self, sha256_hex, result, model):
        super().set_vision_cache(sha256_hex, result, model)
        self._save()

    def check_and_increment_ai_usage(self, uid):
        res = super().check_and_increment_ai_usage(uid)
        self._save()
        return res

    def upsert_match(self, match_doc):
        res = super().upsert_match(match_doc)
        self._save()
        return res

    def update_match(self, match_id, updates):
        res = super().update_match(match_id, updates)
        self._save()
        return res

    def set_verification(self, match_id, doc):
        res = super().set_verification(match_id, doc)
        self._save()
        return res

    def update_verification(self, match_id, updates):
        res = super().update_verification(match_id, updates)
        self._save()
        return res

    def create_recovery_tx(self, recovery_doc):
        res = super().create_recovery_tx(recovery_doc)
        self._save()
        return res

    def update_recovery(self, match_id, updates):
        res = super().update_recovery(match_id, updates)
        self._save()
        return res

    def confirm_handover_tx(self, match_id, actor_uid):
        res = super().confirm_handover_tx(match_id, actor_uid)
        self._save()
        return res

    def create_notification(self, uid, notif_type, title, message, link, dedupe_key):
        res = super().create_notification(uid, notif_type, title, message, link, dedupe_key)
        self._save()
        return res

    def mark_notification_read(self, uid, notification_id):
        res = super().mark_notification_read(uid, notification_id)
        self._save()
        return res

    def mark_all_notifications_read(self, uid):
        res = super().mark_all_notifications_read(uid)
        self._save()
        return res

    def log_agent_event(self, agent_name, event_type, status, summary, report_id="", match_id="", retryable=False, retry_payload=None):
        res = super().log_agent_event(agent_name, event_type, status, summary, report_id, match_id, retryable, retry_payload)
        self._save()
        return res


class StoreProxy:
    """Delegates to FirestoreStore in production/dev or an injected store in Pytest."""

    def __init__(self) -> None:
        self._prod = FirestoreStore()
        self._override: Optional[Any] = None

    def use_test_store(self, test_store: Optional[Any]) -> None:
        self._override = test_store

    def __getattr__(self, name: str):
        target = self._override if self._override is not None else self._prod
        return getattr(target, name)


store = StoreProxy()
