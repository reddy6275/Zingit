"""Initial health and startup tests for FINDINGIT ai."""

from app import create_app


def test_healthz_returns_200():
    app = create_app({"TESTING": True, "APP_ENV": "test"})
    client = app.test_client()
    res = client.get("/healthz")
    assert res.status_code == 200
    data = res.get_json()
    assert data["status"] == "ok"
    assert data["service"] == "findingit-ai"


def test_security_headers_present():
    app = create_app({"TESTING": True, "APP_ENV": "production"})
    client = app.test_client()
    assert app.debug is False
    res = client.get("/healthz")
    assert res.headers["X-Content-Type-Options"] == "nosniff"
    assert res.headers["X-Frame-Options"] == "DENY"
