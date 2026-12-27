from flask import Blueprint, g, jsonify, request

from ..extensions import db
from ..helpers import ApiError, audit, login_required, money, move_stock, text, whole
from ..models import Product, StockMovement

bp = Blueprint("products", __name__)


def _owner():
    return g.user.role == "owner"


def _get(product_id):
    product = db.session.get(Product, product_id)
    if not product:
        raise ApiError("Product not found", 404)
    return product


@bp.get("")
@login_required()
def list_products():
    query = Product.query
    if not (_owner() and request.args.get("include_inactive")):
        query = query.filter_by(is_active=True)
    products = query.order_by(Product.category, Product.name).all()
    return jsonify([p.to_dict(include_cost=_owner()) for p in products])


@bp.post("")
@login_required(roles=["owner"])
def create_product():
    data = request.get_json(silent=True) or {}
    sku = text(data.get("sku"), "SKU", max_len=40).upper()
    if Product.query.filter_by(sku=sku).first():
        raise ApiError(f"SKU {sku} already exists", 409)

    sell = money(data.get("sell_price"), "Selling price")
    floor = money(data.get("min_price", sell), "Lowest price")
    if floor > sell:
        raise ApiError("The lowest price cannot be above the selling price")

    product = Product(
        sku=sku,
        name=text(data.get("name"), "Name", max_len=160),
        category=text(data.get("category"), "Category", required=False, max_len=60) or "General",
        buy_price=money(data.get("buy_price", 0), "Buying price"),
        sell_price=sell,
        min_price=floor,
        stock=0,
        reorder_level=whole(data.get("reorder_level", 3), "Reorder level"),
        tracks_serial=bool(data.get("tracks_serial")),
        warranty_months=whole(data.get("warranty_months", 0), "Warranty months"),
    )
    db.session.add(product)
    db.session.flush()

    opening = whole(data.get("stock", 0), "Opening stock")
    if opening:
        move_stock(g.user, product, opening, "restock", note="Opening stock")
    audit(g.user, "product.create", "product", product.id, {"sku": sku, "name": product.name, "sell_price": float(sell)})
    db.session.commit()
    return jsonify(product.to_dict(include_cost=True)), 201


@bp.put("/<int:product_id>")
@login_required(roles=["owner"])
def update_product(product_id):
    product = _get(product_id)
    data = request.get_json(silent=True) or {}
    before = product.to_dict(include_cost=True)

    if "name" in data:
        product.name = text(data["name"], "Name", max_len=160)
    if "category" in data:
        product.category = text(data["category"], "Category", required=False, max_len=60) or "General"
    if "buy_price" in data:
        product.buy_price = money(data["buy_price"], "Buying price")
    if "sell_price" in data:
        product.sell_price = money(data["sell_price"], "Selling price")
    if "min_price" in data:
        product.min_price = money(data["min_price"], "Lowest price")
    if product.min_price > product.sell_price:
        raise ApiError("The lowest price cannot be above the selling price")
    if "reorder_level" in data:
        product.reorder_level = whole(data["reorder_level"], "Reorder level")
    if "tracks_serial" in data:
        product.tracks_serial = bool(data["tracks_serial"])
    if "warranty_months" in data:
        product.warranty_months = whole(data["warranty_months"], "Warranty months")
    if "is_active" in data:
        product.is_active = bool(data["is_active"])

    after = product.to_dict(include_cost=True)
    changes = {k: {"from": before[k], "to": after[k]} for k in after if before.get(k) != after[k]}
    if changes:
        audit(g.user, "product.update", "product", product.id, {"name": product.name, "changes": changes})
    db.session.commit()
    return jsonify(after)


@bp.post("/<int:product_id>/restock")
@login_required(roles=["owner"])
def restock(product_id):
    product = _get(product_id)
    data = request.get_json(silent=True) or {}
    qty = whole(data.get("quantity"), "Quantity", 1)
    note = text(data.get("note"), "Note", required=False)
    detail = {"product": product.name, "quantity": qty, "note": note}

    if data.get("buy_price") not in (None, ""):
        new_cost = money(data["buy_price"], "Buying price")
        if new_cost != product.buy_price:
            detail["buy_price"] = {"from": float(product.buy_price), "to": float(new_cost)}
            product.buy_price = new_cost

    move_stock(g.user, product, qty, "restock", note=note)
    audit(g.user, "stock.restock", "product", product.id, detail)
    db.session.commit()
    return jsonify(product.to_dict(include_cost=True))


@bp.post("/<int:product_id>/adjust")
@login_required(roles=["owner"])
def adjust(product_id):
    product = _get(product_id)
    data = request.get_json(silent=True) or {}
    new_stock = whole(data.get("new_stock"), "Counted stock")
    reason = text(data.get("reason"), "A reason for the adjustment", min_len=3)
    change = new_stock - product.stock
    if change == 0:
        raise ApiError("The counted stock matches the system. Nothing to adjust.")

    move_stock(g.user, product, change, "adjustment", note=reason)
    audit(g.user, "stock.adjust", "product", product.id, {"product": product.name, "change": change, "reason": reason})
    db.session.commit()
    return jsonify(product.to_dict(include_cost=True))


@bp.get("/movements")
@login_required(roles=["owner"])
def movements():
    query = StockMovement.query
    if request.args.get("product_id"):
        query = query.filter_by(product_id=whole(request.args["product_id"], "Product", 1))
    rows = query.order_by(StockMovement.id.desc()).limit(300).all()
    return jsonify([m.to_dict() for m in rows])