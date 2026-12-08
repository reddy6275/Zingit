"""Flask application factory for FINDINGIT ai."""

from __future__ import annotations

from typing import Any, Optional

from flask import Flask, jsonify

from app.config import Config, get_public_firebase_config, is_local_dev_mode


def create_app(test_config: Optional[dict[str, Any]] = None) -> Flask:
    """Create and configure the Flask WSGI application."""
    Config.hydrate_secrets()

    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    # Never enable Flask debug mode in production
    if app.config.get("APP_ENV") == "production":
        app.config["DEBUG"] = False
        app.debug = False

    if is_local_dev_mode() and not app.config.get("TESTING"):
        from app.services.firestore_service import LocalJsonDevStore, store

        store.use_test_store(LocalJsonDevStore())

    from app.routes.api import api_bp
    from app.routes.pages import pages_bp

    app.register_blueprint(pages_bp)
    app.register_blueprint(api_bp)

    @app.context_processor
    def inject_globals() -> dict[str, Any]:
        return {
            "app_name": "FINDINGIT ai",
            "tagline": "Lost things. Found stories.",
            "firebase_config": get_public_firebase_config(),
            "local_dev_mode": is_local_dev_mode(),
        }

    @app.after_request
    def apply_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(self), microphone=(), geolocation=()")
        return response

    @app.errorhandler(413)
    def payload_too_large(_err):
        return jsonify({"error": "Uploaded payload exceeds the 6 MB limit."}), 413

    @app.errorhandler(404)
    def not_found(_err):
        return jsonify({"error": "Resource not found."}), 404

    return app
