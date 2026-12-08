"""Firebase ID token authentication & local development session verification."""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
from functools import wraps
from typing import Any, Callable, Optional

from flask import current_app, g, jsonify, request

from app.config import Config, is_local_dev_mode
from app.extensions import get_firebase_app

logger = logging.getLogger(__name__)


def _extract_bearer_token() -> Optional[str]:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
        return token or None
    return None


def issue_local_dev_token(uid: str) -> str:
    """Issue a signed HMAC token for local development ONLY (blocked in production/Cloud Run)."""
    if not is_local_dev_mode():
        raise RuntimeError("Local dev tokens are disabled outside local development.")
    clean_uid = re.sub(r"[^a-zA-Z0-9_-]", "", uid)[:48] or "local_user"
    sig = hmac.new(Config.SECRET_KEY.encode("utf-8"), clean_uid.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"local:{clean_uid}:{sig}"


def _verify_local_dev_token(token: str) -> dict[str, Any]:
    if not is_local_dev_mode():
        raise ValueError("Local dev auth is disabled in this environment.")
    parts = token.split(":", 2)
    if len(parts) != 3 or parts[0] != "local":
        raise ValueError("Malformed local token.")
    _, uid, sig = parts
    expected = hmac.new(Config.SECRET_KEY.encode("utf-8"), uid.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        raise ValueError("Invalid local token signature.")
    return {"uid": uid, "firebase": {"sign_in_provider": "local_dev_anonymous"}}


def verify_firebase_token(id_token: str) -> dict[str, Any]:
    """Verify a Firebase ID token using Firebase Admin SDK (or signed local dev token in local dev only)."""
    if id_token.startswith("local:") and is_local_dev_mode():
        return _verify_local_dev_token(id_token)

    from firebase_admin import auth as fb_auth

    fb_app = get_firebase_app()
    if fb_app is None and not current_app.config.get("TESTING"):
        raise RuntimeError("Firebase Admin SDK is not initialized on server.")
    return fb_auth.verify_id_token(id_token, app=fb_app)


def require_auth(fn: Callable) -> Callable:
    """Protect API endpoints by requiring a valid verified ID token."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        token = _extract_bearer_token()
        if not token:
            return jsonify({"error": "Authentication required. Provide a valid Bearer ID token."}), 401

        try:
            claims = verify_firebase_token(token)
        except RuntimeError as exc:
            logger.error("Auth infrastructure unavailable: %s", exc)
            return jsonify({"error": "Authentication service is not configured on the server."}), 503
        except Exception as exc:
            logger.info("Rejected invalid authentication token: %s", exc)
            return jsonify({"error": "Invalid or expired authentication token."}), 401

        uid = claims.get("uid") or claims.get("user_id") or claims.get("sub")
        if not uid:
            return jsonify({"error": "Authenticated token missing user identifier."}), 401

        g.uid = str(uid)
        g.auth_claims = claims

        try:
            from app.services.firestore_service import store

            store.upsert_user(g.uid, claims)
        except Exception as exc:  # pragma: no cover
            logger.debug("User upsert skipped: %s", exc)

        return fn(*args, **kwargs)

    return wrapper
