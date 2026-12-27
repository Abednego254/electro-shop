import json
from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from functools import wraps

from flask import current_app, g, jsonify
from flask_jwt_extended import get_jwt_identity, verify_jwt_in_request

from .extensions import db
from .models import AuditLog, StockMovement, User, utcnow


class ApiError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


def login_required(roles=None):
    """Checks the account in the database on every request, so disabling or demoting someone takes effect at once."""

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            verify_jwt_in_request()
            user = db.session.get(User, int(get_jwt_identity()))
            if not user or not user.is_active:
                return jsonify(error="This account is disabled"), 401
            if roles and user.role not in roles:
                return jsonify(error="Only the owner can do this"), 403
            g.user = user
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def audit(user, action, entity=None, entity_id=None, detail=None, at=None):
    db.session.add(
        AuditLog(
            user_id=user.id if user else None,
            action=action,
            entity=entity,
            entity_id=entity_id,
            detail=json.dumps(detail, default=str) if detail is not None else None,
            created_at=at or utcnow(),
        )
    )


def move_stock(user, product, change, reason, reference=None, note=None, at=None):
    product.stock += change
    db.session.add(
        StockMovement(
            product=product,
            change=change,
            balance_after=product.stock,
            reason=reason,
            reference=reference,
            note=note,
            user_id=user.id,
            created_at=at or utcnow(),
        )
    )


def money(value, field="Price"):
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        raise ApiError(f"{field} must be a number")
    if amount < 0:
        raise ApiError(f"{field} cannot be negative")
    return amount


def whole(value, field, minimum=0):
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ApiError(f"{field} must be a whole number")
    if number < minimum:
        raise ApiError(f"{field} must be at least {minimum}")
    return number


def text(value, field, required=True, max_len=255, min_len=1):
    value = (value or "").strip() if isinstance(value, str) or value is None else str(value).strip()
    if required and len(value) < min_len:
        raise ApiError(f"{field} is required" if min_len == 1 else f"{field} needs at least {min_len} characters")
    return value[:max_len] or None


def local_range(date_from, date_to):
    """Turn shop-local dates (YYYY-MM-DD, inclusive) into a UTC [start, end) window. Defaults to today."""
    offset = timedelta(hours=current_app.config["TZ_OFFSET_HOURS"])
    today = (utcnow() + offset).date()

    def parse(value, default):
        if not value:
            return default
        try:
            return datetime.strptime(value, "%Y-%m-%d").date()
        except ValueError:
            raise ApiError("Dates must look like 2026-12-23")

    first = parse(date_from, today)
    last = parse(date_to, today)
    if last < first:
        raise ApiError("The end date is before the start date")
    start = datetime.combine(first, time.min) - offset
    end = datetime.combine(last + timedelta(days=1), time.min) - offset
    return start, end