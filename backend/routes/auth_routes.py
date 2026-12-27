from datetime import timedelta

from flask import Blueprint, g, jsonify, request
from flask_jwt_extended import create_access_token

from ..helpers import audit, login_required
from ..extensions import db
from ..models import User

bp = Blueprint("auth", __name__)


@bp.post("/login")
def login():
    data = request.get_json(silent=True) or {}
    username = str(data.get("username") or "").strip().lower()
    user = User.query.filter_by(username=username).first()

    if not user or not user.check_password(str(data.get("password") or "")):
        audit(user, "login.failed", "user", user.id if user else None, {"username": username})
        db.session.commit()
        return jsonify(error="Wrong username or password"), 401
    if not user.is_active:
        return jsonify(error="This account is disabled. Ask the owner."), 403

    audit(user, "login", "user", user.id)
    db.session.commit()
    token = create_access_token(identity=str(user.id), expires_delta=timedelta(hours=12))
    return jsonify(access_token=token, user=user.to_dict())


@bp.get("/me")
@login_required()
def me():
    return jsonify(g.user.to_dict())