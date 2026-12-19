import logging
import os
import click
from flask import Flask, jsonify
from dotenv import load_dotenv
from pathlib import Path
from flask_jwt_extended.exceptions import CSRFError


# Load .env from project root
BASE_DIR = Path(__file__).resolve().parent.parent.parent
ENV_PATH = BASE_DIR / ".env"

load_dotenv(ENV_PATH)

from app.config import Config
from app.extensions import db, jwt, bcrypt, cors, migrate


def create_app():
    app = Flask(__name__)

    # Load config
    Config.validate()
    app.config.from_object(Config)
    app.logger.setLevel(logging.INFO)


    # Extensions
    db.init_app(app)
    migrate.init_app(app, db)
    jwt.init_app(app)
    bcrypt.init_app(app)

    cors.init_app(
        app,
        supports_credentials=True,
        origins=list(app.config["CORS_ORIGINS"]),
        allow_headers=["Content-Type", "X-CSRF-TOKEN"],
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    )


    # Routes
    from app.routes.auth_routes import auth_bp
    app.register_blueprint(
        auth_bp,
        url_prefix="/api"
    )


    from app.routes.meetings_routes import meetings_bp
    app.register_blueprint(
        meetings_bp,
        url_prefix="/api"
    )


    # Database
    if app.config["AUTO_CREATE_SCHEMA"]:
        with app.app_context():
            from app.models import user, meeting
            from app.models import chat_message
            db.create_all()

    @app.cli.command("recover-stale-meetings")
    def recover_stale_meetings_command():
        """Recover meetings abandoned beyond the configured timeout."""
        from app.controllers.ai_controller import recover_stale_meetings

        try:
            result = recover_stale_meetings()
        except Exception as exc:
            app.logger.exception("Stale meeting recovery command failed")
            raise click.ClickException("Stale meeting recovery failed.") from exc
        click.echo(
            "Examined: {examined}; recovered: {recovered}; exhausted: {exhausted}".format(
                **result
            )
        )


    @app.errorhandler(404)
    def not_found(e):
        return jsonify({"error": "Not found"}), 404

    @app.errorhandler(400)
    def bad_request(e):
        return jsonify({"error": "Invalid request."}), 400

    @app.errorhandler(413)
    def too_large(e):
        return jsonify({"errors": {"file": "The uploaded file is too large."}}), 413

    @app.errorhandler(CSRFError)
    def csrf_error(e):
        return jsonify({"error": "CSRF validation failed."}), 401

    @app.errorhandler(500)
    def internal_error(e):
        app.logger.exception("Unhandled application error")
        return jsonify({"error": "An internal server error occurred."}), 500

    @app.errorhandler(Exception)
    def unhandled_error(e):
        app.logger.exception("Unhandled exception")
        return jsonify({"error": "An internal server error occurred."}), 500

    @jwt.unauthorized_loader
    def jwt_missing(reason):
        return jsonify({"error": "Authentication required."}), 401

    @jwt.invalid_token_loader
    def jwt_invalid(reason):
        return jsonify({"error": "Invalid authentication token."}), 401

    @jwt.expired_token_loader
    def jwt_expired(jwt_header, jwt_payload):
        return jsonify({"error": "Authentication token expired."}), 401

    @jwt.needs_fresh_token_loader
    def jwt_not_fresh(jwt_header, jwt_payload):
        return jsonify({"error": "A fresh authentication token is required."}), 401

    return app
