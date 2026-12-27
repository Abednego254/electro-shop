from flask import Blueprint, g, jsonify, request

from ..extensions import db
from ..helpers import ApiError, local_range, login_required, whole
from ..models import Sale, SaleItem
from ..services import create_sale, void_sale

bp = Blueprint("sales", __name__)


def _owner():
    return g.user.role == "owner"


def _get(sale_id):
    sale = db.session.get(Sale, sale_id)
    if not sale or (not _owner() and sale.seller_id != g.user.id):
        raise ApiError("Sale not found", 404)
    return sale


@bp.post("")
@login_required()
def new_sale():
    sale = create_sale(g.user, request.get_json(silent=True) or {})
    return jsonify(sale.to_dict(include_cost=_owner())), 201


@bp.get("")
@login_required()
def list_sales():
    args = request.args
    query = Sale.query

    if _owner():
        if args.get("seller_id"):
            query = query.filter(Sale.seller_id == whole(args["seller_id"], "Seller", 1))
    else:
        query = query.filter(Sale.seller_id == g.user.id)

    if args.get("date_from") or args.get("date_to"):
        start, end = local_range(args.get("date_from"), args.get("date_to"))
        query = query.filter(Sale.created_at >= start, Sale.created_at < end)
    if args.get("status") in ("completed", "voided"):
        query = query.filter(Sale.status == args["status"])
    if args.get("product_id"):
        query = query.filter(Sale.items.any(SaleItem.product_id == whole(args["product_id"], "Product", 1)))
    if args.get("flagged"):
        query = query.filter(Sale.items.any(SaleItem.unit_price != SaleItem.list_price))
    if args.get("q"):
        term = args["q"].strip().upper()
        query = query.filter(db.or_(Sale.receipt_no == term, Sale.mpesa_ref == term))

    sales = query.order_by(Sale.id.desc()).limit(300).all()
    return jsonify([s.to_dict(include_cost=_owner()) for s in sales])


@bp.get("/<int:sale_id>")
@login_required()
def get_sale(sale_id):
    return jsonify(_get(sale_id).to_dict(include_cost=_owner()))


@bp.post("/<int:sale_id>/void")
@login_required(roles=["owner"])
def void(sale_id):
    sale = _get(sale_id)
    data = request.get_json(silent=True) or {}
    return jsonify(void_sale(g.user, sale, data.get("reason")).to_dict(include_cost=True))