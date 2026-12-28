import os
import secrets

from dotenv import load_dotenv
from flask import Flask, jsonify, send_from_directory
from werkzeug.exceptions import HTTPException

from .extensions import db, jwt
from .helpers import ApiError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def create_app(test_config=None):
    load_dotenv()
    frontend = os.path.join(ROOT, "frontend")
    app = Flask(__name__, static_folder=frontend, static_url_path="/static")

    secret = os.getenv("JWT_SECRET_KEY")
    if not secret:
        secret = secrets.token_hex(32)
        print("JWT_SECRET_KEY is not set: using a temporary key, so everyone is logged out on restart.")

    app.config.update(
        SQLALCHEMY_DATABASE_URI=os.getenv("DATABASE_URL", "sqlite:///shop.db"),
        JWT_SECRET_KEY=secret,
        TZ_OFFSET_HOURS=int(os.getenv("TZ_OFFSET_HOURS", "3")),
    )
    if test_config:
        app.config.update(test_config)

    db.init_app(app)
    jwt.init_app(app)

    from .routes import assistant_routes, auth_routes, product_routes, report_routes, sale_routes, staff_routes

    app.register_blueprint(assistant_routes.bp, url_prefix="/api/assistant")
    app.register_blueprint(auth_routes.bp, url_prefix="/api/auth")
    app.register_blueprint(product_routes.bp, url_prefix="/api/products")
    app.register_blueprint(sale_routes.bp, url_prefix="/api/sales")
    app.register_blueprint(report_routes.bp, url_prefix="/api/reports")
    app.register_blueprint(staff_routes.bp, url_prefix="/api/staff")

    @app.errorhandler(ApiError)
    def handle_api_error(err):
        db.session.rollback()
        return jsonify(error=err.message), err.status

    @app.errorhandler(HTTPException)
    def handle_http_error(err):
        return jsonify(error=err.description), err.code

    # Every token problem is a plain 401 so the browser knows to send the user back to the login screen.
    @jwt.unauthorized_loader
    @jwt.invalid_token_loader
    def bad_token(reason):
        return jsonify(error="Please log in"), 401

    @jwt.expired_token_loader
    def expired_token(header, payload):
        return jsonify(error="Your session expired. Please log in again."), 401

    @app.get("/")
    def index():
        return send_from_directory(frontend, "index.html")

    with app.app_context():
        from . import models  # noqa: F401

        db.create_all()

    return app