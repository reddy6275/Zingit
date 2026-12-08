"""Server-rendered page routes and public health check for ZINGIT."""

from __future__ import annotations

from datetime import datetime, timezone

from flask import Blueprint, current_app, jsonify, render_template

from app.config import Config
from app.extensions import get_firestore_client
from app.schemas import ALLOWED_CATEGORIES, SAFE_CAMPUS_LOCATIONS

pages_bp = Blueprint("pages", __name__)


@pages_bp.get("/healthz")
def healthz():
    """Public Cloud Run health check reporting service readiness."""
    db_ready = False
    if not current_app.config.get("TESTING"):
        db_ready = get_firestore_client() is not None
    return jsonify(
        {
            "status": "ok",
            "service": "zingit",
            "environment": current_app.config.get("APP_ENV", "development"),
            "gemini_configured": bool(Config.GEMINI_API_KEY),
            "firebase_web_config_ready": bool(
                Config.FIREBASE_API_KEY and Config.FIREBASE_AUTH_DOMAIN and Config.FIREBASE_PROJECT_ID
            ),
            "firestore_client_ready": db_ready,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    ), 200


@pages_bp.get("/")
def landing():
    return render_template("landing.html", active_nav="landing")


@pages_bp.get("/auth")
def auth_page():
    return render_template("auth.html", active_nav="auth")


@pages_bp.get("/dashboard")
def dashboard():
    return render_template("dashboard.html", active_nav="dashboard")


@pages_bp.get("/report/lost")
def report_lost():
    return render_template(
        "report_lost.html",
        active_nav="report_lost",
        categories=ALLOWED_CATEGORIES,
    )


@pages_bp.get("/report/found")
def report_found():
    return render_template(
        "report_found.html",
        active_nav="report_found",
        categories=ALLOWED_CATEGORIES,
        gemini_configured=bool(Config.GEMINI_API_KEY),
    )


@pages_bp.get("/matches")
def matchboard_list():
    return render_template("matchboard.html", active_nav="matches", match_id="")


@pages_bp.get("/matches/<match_id>")
def matchboard_detail(match_id: str):
    return render_template("matchboard.html", active_nav="matches", match_id=match_id)


@pages_bp.get("/verify/<match_id>")
def verify_page(match_id: str):
    return render_template("verify.html", active_nav="matches", match_id=match_id)


@pages_bp.get("/cases")
def cases_page():
    return render_template("cases.html", active_nav="cases", categories=ALLOWED_CATEGORIES)


@pages_bp.get("/agents")
def agents_page():
    return render_template("agents.html", active_nav="agents")


@pages_bp.get("/notifications")
def notifications_page():
    return render_template("notifications.html", active_nav="notifications")


@pages_bp.get("/recovery/<match_id>")
def recovery_page(match_id: str):
    return render_template(
        "recovery.html",
        active_nav="cases",
        match_id=match_id,
        safe_locations=SAFE_CAMPUS_LOCATIONS,
    )
