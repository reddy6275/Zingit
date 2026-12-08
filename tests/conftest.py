"""Shared Pytest fixtures for FINDINGIT ai automated test suite."""

from __future__ import annotations

import io
import pytest
from PIL import Image

from app import create_app
from app.extensions import reset_clients
from app.security import rate_limiter
from app.services.firestore_service import InMemoryTestStore, store


@pytest.fixture()
def test_store():
    mem = InMemoryTestStore()
    store.use_test_store(mem)
    yield mem
    store.use_test_store(None)


@pytest.fixture()
def app(test_store, monkeypatch):
    from app.config import Config

    reset_clients()
    rate_limiter.reset()
    # Keep unit tests isolated from any live .env GEMINI_API_KEY
    monkeypatch.setattr(Config, "GEMINI_API_KEY", "")
    application = create_app({"TESTING": True, "APP_ENV": "test"})

    def fake_verify(token: str, app=None):
        if not token.startswith("uid:"):
            raise ValueError("Invalid test token")
        uid = token.split(":", 1)[1]
        return {"uid": uid, "firebase": {"sign_in_provider": "anonymous"}}

    monkeypatch.setattr("app.auth.verify_firebase_token", fake_verify)
    return application


@pytest.fixture()
def client(app):
    return app.test_client()


def auth_headers(uid: str) -> dict[str, str]:
    return {"Authorization": f"Bearer uid:{uid}"}


def make_test_jpeg_with_exif(color=(40, 110, 200)) -> bytes:
    """Create a valid in-memory JPEG containing synthetic EXIF metadata."""
    img = Image.new("RGB", (320, 240), color=color)
    exif = img.getexif()
    exif[271] = "SecretCameraMake"
    exif[272] = "SecretModelXYZ"
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    return buf.getvalue()
