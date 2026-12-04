"""
Main Application Entry Point for Student Information System (SIS).
Configures Flask, CSRF protection, Blueprint routing, error handlers,
and upload directory structures.
"""

import os
import gzip
import logging
from datetime import timedelta
from flask import Flask, render_template, session, redirect, url_for, request, jsonify
from flask_wtf.csrf import CSRFProtect, CSRFError
from werkzeug.middleware.proxy_fix import ProxyFix
from dotenv import load_dotenv

# Load environment configuration
load_dotenv()

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
)
logger = logging.getLogger("SIS")

def create_app():
    """Application factory initializing extensions, blueprints, and handlers."""
    app = Flask(__name__)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    # Core Configurations
    is_prod = os.getenv("FLASK_ENV", "development").lower() == "production"
    app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "sis_dev_secret_key_983274982347293847")
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=8)
    app.config["WTF_CSRF_TIME_LIMIT"] = 28800  # 8 hours (matches session lifetime for seminars/expos)
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    if is_prod:
        app.config["SESSION_COOKIE_SECURE"] = True
        app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 604800  # 7 days static cache in production
    app.config["MAX_CONTENT_LENGTH"] = 32 * 1024 * 1024  # 32 MB max request for bulk photo ZIP
    app.config["UPLOAD_FOLDER"] = os.path.join(app.root_path, "static", "photos")
    app.config["ID_CARD_FOLDER"] = os.path.join(app.root_path, "static", "id_cards")
    app.config["TEMP_UPLOAD_FOLDER"] = os.path.join(app.root_path, "static", "uploads")

    # Ensure upload directories exist
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    os.makedirs(app.config["ID_CARD_FOLDER"], exist_ok=True)
    os.makedirs(app.config["TEMP_UPLOAD_FOLDER"], exist_ok=True)

    # Initialize CSRF Protection
    csrf = CSRFProtect(app)

    # Global Jinja Context Variables
    @app.context_processor
    def inject_global_vars():
        return {
            "current_user": session.get("user"),
            "current_role": session.get("role"),
            "app_version": "2.0 Pro",
            "app_name": "MITS SIS"
        }

    # Register Blueprints
    from routes.auth import auth_bp
    from routes.dashboard import dashboard_bp
    from routes.departments import departments_bp
    from routes.courses import courses_bp
    from routes.students import students_bp
    from routes.academic import academic_bp
    from routes.reports import reports_bp
    from routes.imports import imports_bp
    from routes.faculty import faculty_bp
    from routes.hod import hod_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(departments_bp)
    app.register_blueprint(courses_bp)
    app.register_blueprint(students_bp)
    app.register_blueprint(academic_bp)
    app.register_blueprint(reports_bp)
    app.register_blueprint(imports_bp)
    app.register_blueprint(faculty_bp)
    app.register_blueprint(hod_bp)

    # Pre-warm DB pool & read cache asynchronously once on first HTTP request in production
    # (never at module import time, avoiding Python import-lock contention under Gunicorn)
    @app.before_request
    def trigger_post_boot_warmup():
        if is_prod and not app.config.get("TESTING") and not app.config.get("_WARMUP_DONE"):
            app.config["_WARMUP_DONE"] = True
            from db import warm_startup_cache
            warm_startup_cache()

    # Public Student Portal direct routing
    @app.route("/portal")
    def portal_root():
        pin = request.args.get("student_id") or request.args.get("pin")
        if pin:
            return redirect(url_for("students.portal", student_id=pin))
        return redirect(url_for("students.portal"))

    # Render Health Check Endpoint
    @app.route("/healthz")
    def healthz():
        return jsonify({"status": "ok", "service": "mits-sis"}), 200

    # Lightweight Gzip compression for fast cloud delivery
    @app.after_request
    def compress_response(response):
        if (
            response.status_code < 200
            or response.status_code >= 300
            or response.direct_passthrough
            or "Content-Encoding" in response.headers
        ):
            return response
        accept_enc = request.headers.get("Accept-Encoding", "")
        if "gzip" not in accept_enc.lower():
            return response
        ct = response.content_type or ""
        if not any(t in ct for t in ("text/html", "text/css", "application/javascript", "application/json")):
            return response
        data = response.get_data()
        if len(data) < 1024:
            return response
        compressed = gzip.compress(data, compresslevel=6)
        response.set_data(compressed)
        response.headers["Content-Encoding"] = "gzip"
        response.headers["Content-Length"] = str(len(compressed))
        vary = response.headers.get("Vary", "")
        if "Accept-Encoding" not in vary:
            response.headers["Vary"] = (vary + ", Accept-Encoding").strip(", ")
        return response

    # Error Handlers
    @app.errorhandler(404)
    def page_not_found(e):
        return render_template("404.html"), 404

    @app.errorhandler(500)
    def internal_server_error(e):
        logger.error(f"Internal server error: {e}")
        return render_template("500.html", error=str(e)), 500

    @app.errorhandler(CSRFError)
    def handle_csrf_error(e):
        logger.warning(f"CSRF validation failed: {e.description}")
        return render_template(
            "500.html",
            error=f"Security token mismatch or expired ({e.description}). Please refresh and try again."
        ), 400

    return app

app = create_app()

if __name__ == "__main__":
    port = int(os.getenv("PORT", 5000))
    debug = os.getenv("FLASK_DEBUG", "True").lower() in ("true", "1", "t")
    print(f"\n==================================================================")
    print(f" MITS SIS - Student Information System")
    print(f" Running at: http://localhost:{port}")
    print(f"==================================================================\n")
    app.run(host="0.0.0.0", port=port, debug=debug)
