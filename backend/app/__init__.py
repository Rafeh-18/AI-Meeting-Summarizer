from flask import Flask
from app.config import Config
from app.extensions import db, jwt, bcrypt, cors


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    db.init_app(app)
    jwt.init_app(app)
    bcrypt.init_app(app)
    cors.init_app(app, supports_credentials=True, origins=[app.config["CORS_ORIGIN"]])

    from app.routes.auth_routes import auth_bp
    app.register_blueprint(auth_bp, url_prefix="/api")

    from app.routes.meetings_routes import meetings_bp
    app.register_blueprint(meetings_bp, url_prefix="/api")

    with app.app_context():
        from app.models import user, meeting  # noqa: F401
        db.create_all()

    @app.errorhandler(404)
    def not_found(e):
        return {"error": "Not found"}, 404

    return app