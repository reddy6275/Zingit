"""Application configuration and optional Google Secret Manager hydration."""

from __future__ import annotations

import logging
import os
from functools import lru_cache
from typing import Optional

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)


def _fetch_cloud_run_project_id() -> Optional[str]:
    """Auto-discover GCP project ID from Cloud Run metadata server when K_SERVICE is set."""
    if not os.getenv("K_SERVICE"):
        return None
    try:
        import urllib.request

        req = urllib.request.Request(
            "http://metadata.google.internal/computeMetadata/v1/project/project-id",
            headers={"Metadata-Flavor": "Google"},
        )
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            return resp.read().decode("utf-8").strip() or None
    except Exception:  # pragma: no cover
        return None


def _fetch_secret(project_id: str, secret_id: str) -> Optional[str]:
    """Fetch latest secret version from Google Secret Manager if enabled."""
    if not project_id or not secret_id:
        return None
    try:
        from google.cloud import secretmanager

        client = secretmanager.SecretManagerServiceClient()
        name = f"projects/{project_id}/secrets/{secret_id}/versions/latest"
        response = client.access_secret_version(request={"name": name})
        return response.payload.data.decode("utf-8").strip()
    except Exception as exc:  # pragma: no cover - depends on GCP runtime
        logger.warning("Secret Manager lookup failed for %s: %s", secret_id, exc)
        return None


class Config:
    """Base configuration for ZINGIT."""

    APP_ENV: str = os.getenv("APP_ENV", "development").lower()
    LOCAL_DEV_MODE: bool = os.getenv("LOCAL_DEV_MODE", "false").lower() == "true"
    TESTING: bool = False
    DEBUG: bool = False

    GOOGLE_CLOUD_PROJECT: str = os.getenv("GOOGLE_CLOUD_PROJECT", "")
    FIRESTORE_DATABASE: str = os.getenv("FIRESTORE_DATABASE", "(default)")
    USE_SECRET_MANAGER: bool = os.getenv("USE_SECRET_MANAGER", "false").lower() == "true"

    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

    SECRET_KEY: str = os.getenv("FLASK_SECRET_KEY", "")

    # Public Firebase Web SDK configuration (safe to pass to client templates)
    FIREBASE_API_KEY: str = os.getenv("FIREBASE_API_KEY", "")
    FIREBASE_AUTH_DOMAIN: str = os.getenv("FIREBASE_AUTH_DOMAIN", "")
    FIREBASE_PROJECT_ID: str = os.getenv("FIREBASE_PROJECT_ID", "") or os.getenv("GOOGLE_CLOUD_PROJECT", "")
    FIREBASE_APP_ID: str = os.getenv("FIREBASE_APP_ID", "")

    MAX_CONTENT_LENGTH: int = 6 * 1024 * 1024  # 6 MB request ceiling
    MAX_IMAGE_BYTES: int = 5 * 1024 * 1024
    MAX_IMAGE_DIMENSION: int = 1280
    FIRESTORE_IMAGE_MAX_B64_BYTES: int = 450_000

    DAILY_AI_LIMIT_PER_USER: int = int(os.getenv("DAILY_AI_LIMIT_PER_USER", "15"))
    DAILY_AI_LIMIT_GLOBAL: int = int(os.getenv("DAILY_AI_LIMIT_GLOBAL", "250"))

    SESSION_COOKIE_HTTPONLY: bool = True
    SESSION_COOKIE_SAMESITE: str = "Lax"
    SESSION_COOKIE_SECURE: bool = os.getenv("APP_ENV", "development").lower() == "production"

    @classmethod
    def hydrate_secrets(cls) -> None:
        """Populate missing sensitive keys from Google Secret Manager and Cloud Run metadata."""
        if not cls.GOOGLE_CLOUD_PROJECT:
            cls.GOOGLE_CLOUD_PROJECT = _fetch_cloud_run_project_id() or ""

        if cls.USE_SECRET_MANAGER and cls.GOOGLE_CLOUD_PROJECT:
            if not cls.GEMINI_API_KEY:
                cls.GEMINI_API_KEY = _fetch_secret(cls.GOOGLE_CLOUD_PROJECT, "GEMINI_API_KEY") or ""
            if not cls.SECRET_KEY:
                cls.SECRET_KEY = _fetch_secret(cls.GOOGLE_CLOUD_PROJECT, "FLASK_SECRET_KEY") or ""
            for fb_attr in ("FIREBASE_API_KEY", "FIREBASE_AUTH_DOMAIN", "FIREBASE_PROJECT_ID", "FIREBASE_APP_ID"):
                if not getattr(cls, fb_attr):
                    setattr(cls, fb_attr, _fetch_secret(cls.GOOGLE_CLOUD_PROJECT, fb_attr) or "")

        if not cls.FIREBASE_PROJECT_ID and cls.GOOGLE_CLOUD_PROJECT:
            cls.FIREBASE_PROJECT_ID = cls.GOOGLE_CLOUD_PROJECT

        get_public_firebase_config.cache_clear()

        if not cls.SECRET_KEY:
            if cls.APP_ENV == "production":
                # Ephemeral cryptographically random fallback avoids hardcoded secret in prod
                cls.SECRET_KEY = os.urandom(32).hex()
            else:
                cls.SECRET_KEY = "dev-local-ephemeral-key-do-not-use-in-prod"


@lru_cache(maxsize=1)
def get_public_firebase_config() -> dict[str, str]:
    """Return non-sensitive Firebase Web SDK config for client-side Anonymous Auth."""
    return {
        "apiKey": Config.FIREBASE_API_KEY,
        "authDomain": Config.FIREBASE_AUTH_DOMAIN,
        "projectId": Config.FIREBASE_PROJECT_ID,
        "appId": Config.FIREBASE_APP_ID,
    }


def is_local_dev_mode() -> bool:
    """Allow local JSON + local anonymous auth ONLY in local non-Cloud-Run development."""
    if os.getenv("K_SERVICE"):
        return False
    if Config.APP_ENV != "development":
        return False
    return Config.LOCAL_DEV_MODE
