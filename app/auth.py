"""Firebase ID token authentication & authorization decorators."""

from __future__ import annotations

import logging
from functools import wraps
from typing import Any, Callable, Optional

from flask import current_app, g, jsonify, request

from app.extensions import get_firebase_app

logger = logging.getLogger(__name__)


def _extract_bearer_token() -> Optional[str]:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
        return token or None
    return None


def verify_firebase_token(id_token: str) -> dict[str, Any]:
    """Verify a Firebase ID token using Firebase Admin SDK."""
    from firebase_admin import auth as fb_auth

    fb_app = get_firebase_app()
    if fb_app is None and not current_app.config.get("TESTING"):
        raise RuntimeError("Firebase Admin SDK is not initialized on server.")
    return fb_auth.verify_id_token(id_token, app=fb_app)


def require_auth(fn: Callable) -> Callable:
    """Protect API endpoints by requiring a valid Firebase ID token."""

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
            logger.info("Rejected invalid Firebase token: %s", exc)
            return jsonify({"error": "Invalid or expired authentication token."}), 401

        uid = claims.get("uid") or claims.get("user_id") or claims.get("sub")
        if not uid:
            return jsonify({"error": "Authenticated token missing user identifier."}), 401

        g.uid = str(uid)
        g.auth_claims = claims

        # Ensure user record exists in Firestore (best-effort)
        try:
            from app.services.firestore_service import store

            store.upsert_user(g.uid, claims)
        except Exception as exc:  # pragma: no cover
            logger.debug("User upsert skipped: %s", exc)

        return fn(*args, **kwargs)

    return wrapper
