"""Lazy Google Cloud, Firebase Admin, and Gemini client management."""

from __future__ import annotations

import logging
from typing import Any, Optional

from app.config import Config

logger = logging.getLogger(__name__)

_firestore_client: Any = None
_firebase_app: Any = None
_genai_client: Any = None


def get_firestore_client() -> Optional[Any]:
    """Return a singleton Google Cloud Firestore client using ADC."""
    global _firestore_client
    if _firestore_client is not None:
        return _firestore_client
    try:
        from google.cloud import firestore

        kwargs: dict[str, Any] = {}
        if Config.GOOGLE_CLOUD_PROJECT:
            kwargs["project"] = Config.GOOGLE_CLOUD_PROJECT
        if Config.FIRESTORE_DATABASE and Config.FIRESTORE_DATABASE != "(default)":
            kwargs["database"] = Config.FIRESTORE_DATABASE
        _firestore_client = firestore.Client(**kwargs)
        return _firestore_client
    except Exception as exc:
        logger.warning("Firestore client initialization unavailable: %s", exc)
        return None


def get_firebase_app() -> Optional[Any]:
    """Initialize and return the Firebase Admin SDK app using ADC."""
    global _firebase_app
    if _firebase_app is not None:
        return _firebase_app
    try:
        import firebase_admin
        from firebase_admin import credentials

        if firebase_admin._apps:
            _firebase_app = firebase_admin.get_app()
            return _firebase_app

        options: dict[str, Any] = {}
        project_id = Config.FIREBASE_PROJECT_ID or Config.GOOGLE_CLOUD_PROJECT
        if project_id:
            options["projectId"] = project_id

        cred = credentials.ApplicationDefault()
        _firebase_app = firebase_admin.initialize_app(cred, options or None)
        return _firebase_app
    except Exception as exc:
        logger.warning("Firebase Admin initialization unavailable: %s", exc)
        return None


def get_genai_client() -> Optional[Any]:
    """Return a singleton Google GenAI SDK client if GEMINI_API_KEY is configured."""
    global _genai_client
    if _genai_client is not None:
        return _genai_client
    api_key = Config.GEMINI_API_KEY
    if not api_key:
        return None
    try:
        from google import genai

        _genai_client = genai.Client(api_key=api_key)
        return _genai_client
    except Exception as exc:
        logger.warning("Google GenAI client initialization failed: %s", exc)
        return None


def reset_clients() -> None:
    """Reset cached clients (used by automated tests)."""
    global _firestore_client, _firebase_app, _genai_client
    _firestore_client = None
    _firebase_app = None
    _genai_client = None
