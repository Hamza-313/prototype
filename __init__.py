"""DataDoctor PK application factory.

Security configuration (Priority 1 improvement):
- SECRET_KEY comes from the environment. There is no hardcoded fallback:
  in production the app refuses to start without one; in local development
  an ephemeral random key is generated per restart (sessions reset).
- CSRF protection (Flask-WTF) covers every state-changing request.
- Session cookies are HttpOnly + SameSite=Lax always, and Secure (HTTPS
  only) in production. Security headers are set on every response.

Production example:
    FLASK_ENV=production SECRET_KEY=<long-random-value> python run.py
See .env.example. Never commit a real SECRET_KEY to git.
"""

import os
import secrets
import warnings
from datetime import timedelta

from flask import Flask, jsonify
from flask_wtf.csrf import CSRFProtect
from werkzeug.exceptions import RequestEntityTooLarge

from .db import init_db

csrf = CSRFProtect()


def _is_production():
    return os.environ.get("FLASK_ENV", "").lower() == "production" or \
        os.environ.get("APP_ENV", "").lower() == "production"


def _secret_key(test_config):
    if test_config and test_config.get("SECRET_KEY"):
        return test_config["SECRET_KEY"]
    key = os.environ.get("SECRET_KEY")
    if key:
        return key
    if _is_production():
        raise RuntimeError(
            "SECRET_KEY environment variable must be set in production. "
            "Generate one with: python -c \"import secrets; print(secrets.token_hex(32))\""
        )
    warnings.warn(
        "SECRET_KEY is not set; using an ephemeral development key. "
        "Sessions will reset on restart. Set SECRET_KEY in the environment "
        "for any real deployment.",
        stacklevel=2,
    )
    return secrets.token_hex(32)


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    production = _is_production()
    app.config.from_mapping(
        SECRET_KEY=_secret_key(test_config),
        MAX_CONTENT_LENGTH=10 * 1024 * 1024,  # 10 MB upload limit (NFR-14)
        DATABASE=os.path.join(app.instance_path, "datadoctor.db"),
        UPLOAD_FOLDER=os.path.join(app.instance_path, "uploads"),
        # Secure session cookies: HttpOnly + SameSite always; Secure in
        # production so the cookie is only sent over HTTPS.
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=production,
        PERMANENT_SESSION_LIFETIME=timedelta(days=7),
        WTF_CSRF_TIME_LIMIT=None,  # token lives as long as the session
    )
    if test_config:
        app.config.update(test_config)

    os.makedirs(app.instance_path, exist_ok=True)
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    init_db(app.config["DATABASE"])

    csrf.init_app(app)

    from .routes import bp

    app.register_blueprint(bp)

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; "
            "script-src 'self' https://cdn.jsdelivr.net https://cdn.plot.ly; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; "
            "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'",
        )
        if production:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response

    @app.errorhandler(RequestEntityTooLarge)
    def too_large(_error):
        return jsonify(error="File is too large. Maximum upload size is 10 MB."), 413

    @app.errorhandler(400)
    def bad_request(error):
        # Includes CSRF failures; keep the message clear but non-technical.
        description = getattr(error, "description", "") or ""
        if "CSRF" in description:
            return jsonify(error="Your session expired or the form was invalid. "
                                 "Please refresh the page and try again."), 400
        return jsonify(error="The request could not be understood."), 400

    @app.errorhandler(404)
    def not_found(_error):
        return jsonify(error="The requested resource was not found."), 404

    @app.errorhandler(500)
    def server_error(_error):
        # NFR-17: never leak internal error details to the user.
        return jsonify(error="Something went wrong while processing your request."), 500

    return app
