from flask import Blueprint, g, jsonify, request

from ..extensions import db
from ..helpers import ApiError, audit, login_required, text
from ..models import User

bp = Blueprint("staff", __name__)

ROLES = ("owner", "employee")


def _password(value):
    value = str(value or "")
    if len(value) < 6:
        raise ApiError("The password needs at least 6 characters")
    return value


@bp.get("")
@login_required(roles=["owner"])
def list_staff():
    return jsonify([u.to_dict() for u in User.query.order_by(User.role.desc(), User.full_name).all()])


@bp.post("")
@login_required(roles=["owner"])
def create_staff():
    data = request.get_json(silent=True) or {}
    username = text(data.get("username"), "Username", max_len=80, min_len=3).lower()
    if User.query.filter_by(username=username).first():
        raise ApiError("That username is taken", 409)
    role = data.get("role", "employee")
    if role not in ROLES:
        raise ApiError("Role must be owner or employee")

    user = User(username=username, full_name=text(data.get("full_name"), "Full name", max_len=120), role=role)
    user.set_password(_password(data.get("password")))
    db.session.add(user)
    db.session.flush()
    audit(g.user, "staff.create", "user", user.id, {"username": username, "role": role})
    db.session.commit()
    return jsonify(user.to_dict()), 201


@bp.put("/<int:user_id>")
@login_required(roles=["owner"])
def update_staff(user_id):
    user = db.session.get(User, user_id)
    if not user:
        raise ApiError("Person not found", 404)
    data = request.get_json(silent=True) or {}
    changes = {}

    if "full_name" in data:
        user.full_name = text(data["full_name"], "Full name", max_len=120)
        changes["full_name"] = user.full_name
    if "role" in data and data["role"] != user.role:
        if data["role"] not in ROLES:
            raise ApiError("Role must be owner or employee")
        user.role = data["role"]
        changes["role"] = user.role
    if "is_active" in data and bool(data["is_active"]) != user.is_active:
        user.is_active = bool(data["is_active"])
        changes["is_active"] = user.is_active
    if data.get("password"):
        user.set_password(_password(data["password"]))
        changes["password"] = "reset"

    owners = User.query.filter_by(role="owner", is_active=True).count()
    if owners == 0:
        db.session.rollback()
        raise ApiError("There must be at least one active owner")

    if changes:
        audit(g.user, "staff.update", "user", user.id, {"username": user.username, **changes})
    db.session.commit()
    return jsonify(user.to_dict())