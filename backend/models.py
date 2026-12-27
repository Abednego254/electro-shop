import json
from datetime import datetime, timezone

from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def iso(dt):
    return dt.isoformat() + "Z" if dt else None


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    full_name = db.Column(db.String(120), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="employee")  # owner | employee
    password_hash = db.Column(db.String(256), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=utcnow)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def to_dict(self):
        return {
            "id": self.id,
            "username": self.username,
            "full_name": self.full_name,
            "role": self.role,
            "is_active": self.is_active,
        }


class Product(db.Model):
    __tablename__ = "products"

    id = db.Column(db.Integer, primary_key=True)
    sku = db.Column(db.String(40), unique=True, nullable=False)
    name = db.Column(db.String(160), nullable=False)
    category = db.Column(db.String(60), default="General")
    buy_price = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    sell_price = db.Column(db.Numeric(12, 2), nullable=False)
    min_price = db.Column(db.Numeric(12, 2), nullable=False)  # floor employees cannot go below
    stock = db.Column(db.Integer, nullable=False, default=0)
    reorder_level = db.Column(db.Integer, nullable=False, default=3)
    tracks_serial = db.Column(db.Boolean, nullable=False, default=False)
    warranty_months = db.Column(db.Integer, nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    def to_dict(self, include_cost=False):
        d = {
            "id": self.id,
            "sku": self.sku,
            "name": self.name,
            "category": self.category,
            "sell_price": float(self.sell_price),
            "stock": self.stock,
            "reorder_level": self.reorder_level,
            "low_stock": self.stock <= self.reorder_level,
            "tracks_serial": self.tracks_serial,
            "warranty_months": self.warranty_months,
            "is_active": self.is_active,
        }
        if include_cost:
            d["buy_price"] = float(self.buy_price)
            d["min_price"] = float(self.min_price)
        return d


class Sale(db.Model):
    __tablename__ = "sales"

    id = db.Column(db.Integer, primary_key=True)
    receipt_no = db.Column(db.String(20), unique=True)
    seller_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    payment_method = db.Column(db.String(20), nullable=False)  # cash | mpesa | card
    mpesa_ref = db.Column(db.String(30), unique=True)  # M-Pesa transaction code, matched against till statement
    customer_name = db.Column(db.String(120))
    customer_phone = db.Column(db.String(30))
    total = db.Column(db.Numeric(12, 2), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="completed")  # completed | voided
    void_reason = db.Column(db.String(255))
    voided_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    voided_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=utcnow, index=True)

    seller = db.relationship("User", foreign_keys=[seller_id])
    voided_by = db.relationship("User", foreign_keys=[voided_by_id])
    items = db.relationship("SaleItem", backref="sale", cascade="all, delete-orphan")

    def to_dict(self, include_cost=False):
        return {
            "id": self.id,
            "receipt_no": self.receipt_no,
            "seller_id": self.seller_id,
            "seller": self.seller.full_name,
            "payment_method": self.payment_method,
            "mpesa_ref": self.mpesa_ref,
            "customer_name": self.customer_name,
            "customer_phone": self.customer_phone,
            "total": float(self.total),
            "status": self.status,
            "void_reason": self.void_reason,
            "voided_by": self.voided_by.full_name if self.voided_by else None,
            "voided_at": iso(self.voided_at),
            "created_at": iso(self.created_at),
            "flagged": any(i.price_changed for i in self.items),
            "items": [i.to_dict(include_cost) for i in self.items],
        }


class SaleItem(db.Model):
    """Prices and names are copied at the time of sale so later edits never rewrite history."""

    __tablename__ = "sale_items"

    id = db.Column(db.Integer, primary_key=True)
    sale_id = db.Column(db.Integer, db.ForeignKey("sales.id"), nullable=False)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False)
    product_name = db.Column(db.String(160), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    list_price = db.Column(db.Numeric(12, 2), nullable=False)
    unit_price = db.Column(db.Numeric(12, 2), nullable=False)
    buy_price = db.Column(db.Numeric(12, 2), nullable=False)
    price_reason = db.Column(db.String(255))
    serial_number = db.Column(db.String(60))

    @property
    def price_changed(self):
        return self.unit_price != self.list_price

    def to_dict(self, include_cost=False):
        d = {
            "product_id": self.product_id,
            "product_name": self.product_name,
            "quantity": self.quantity,
            "list_price": float(self.list_price),
            "unit_price": float(self.unit_price),
            "line_total": float(self.unit_price * self.quantity),
            "price_changed": self.price_changed,
            "price_reason": self.price_reason,
            "serial_number": self.serial_number,
        }
        if include_cost:
            d["buy_price"] = float(self.buy_price)
        return d


class StockMovement(db.Model):
    """Append-only ledger: every change to a product's stock is one row here."""

    __tablename__ = "stock_movements"

    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=False, index=True)
    change = db.Column(db.Integer, nullable=False)
    balance_after = db.Column(db.Integer, nullable=False)
    reason = db.Column(db.String(20), nullable=False)  # sale | restock | adjustment | void
    reference = db.Column(db.String(40))
    note = db.Column(db.String(255))
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)

    product = db.relationship("Product")
    user = db.relationship("User")

    def to_dict(self):
        return {
            "id": self.id,
            "product_id": self.product_id,
            "product": self.product.name,
            "change": self.change,
            "balance_after": self.balance_after,
            "reason": self.reason,
            "reference": self.reference,
            "note": self.note,
            "user": self.user.full_name,
            "created_at": iso(self.created_at),
        }


class AuditLog(db.Model):
    """Append-only record of who did what. Nothing in the app edits or deletes these rows."""

    __tablename__ = "audit_log"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    action = db.Column(db.String(40), nullable=False, index=True)
    entity = db.Column(db.String(40))
    entity_id = db.Column(db.Integer)
    detail = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=utcnow, index=True)

    user = db.relationship("User")

    def to_dict(self):
        return {
            "id": self.id,
            "user": self.user.full_name if self.user else None,
            "action": self.action,
            "entity": self.entity,
            "entity_id": self.entity_id,
            "detail": json.loads(self.detail) if self.detail else None,
            "created_at": iso(self.created_at),
        }