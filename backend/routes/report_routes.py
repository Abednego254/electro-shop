from collections import defaultdict

from flask import Blueprint, jsonify, request

from ..helpers import local_range, login_required, whole
from ..models import AuditLog, Product, Sale

bp = Blueprint("reports", __name__)


@bp.get("/summary")
@login_required(roles=["owner"])
def summary():
    start, end = local_range(request.args.get("date_from"), request.args.get("date_to"))
    return jsonify(build_summary(start, end))


def build_summary(start, end):
    sales = Sale.query.filter(Sale.created_at >= start, Sale.created_at < end).all()
    done = [s for s in sales if s.status == "completed"]

    totals = {"revenue": 0.0, "cost": 0.0, "discount_given": 0.0, "price_increase": 0.0}
    staff = defaultdict(lambda: {"sales": 0, "revenue": 0.0, "profit": 0.0, "discount_given": 0.0, "flagged_sales": 0, "voided_sales": 0})
    payments = defaultdict(lambda: {"sales": 0, "revenue": 0.0})
    products = defaultdict(lambda: {"quantity": 0, "revenue": 0.0})

    for sale in sales:
        row = staff[(sale.seller_id, sale.seller.full_name)]
        if sale.status == "voided":
            row["voided_sales"] += 1
            continue

        row["sales"] += 1
        row["revenue"] += float(sale.total)
        totals["revenue"] += float(sale.total)
        payments[sale.payment_method]["sales"] += 1
        payments[sale.payment_method]["revenue"] += float(sale.total)
        if sale.to_dict()["flagged"]:
            row["flagged_sales"] += 1

        for item in sale.items:
            cost = float(item.buy_price * item.quantity)
            diff = float((item.list_price - item.unit_price) * item.quantity)
            totals["cost"] += cost
            row["profit"] += float(item.unit_price * item.quantity) - cost
            if diff > 0:
                totals["discount_given"] += diff
                row["discount_given"] += diff
            elif diff < 0:
                totals["price_increase"] += -diff
            products[item.product_name]["quantity"] += item.quantity
            products[item.product_name]["revenue"] += float(item.unit_price * item.quantity)

    low_stock = Product.query.filter(Product.is_active.is_(True), Product.stock <= Product.reorder_level).order_by(Product.stock).all()

    return (
        {
            "from": start.isoformat() + "Z",
            "to": end.isoformat() + "Z",
            "sales_count": len(done),
            "voided_count": len(sales) - len(done),
            "revenue": round(totals["revenue"], 2),
            "profit": round(totals["revenue"] - totals["cost"], 2),
            "discount_given": round(totals["discount_given"], 2),
            "price_increase": round(totals["price_increase"], 2),
            "flagged_count": sum(r["flagged_sales"] for r in staff.values()),
            "by_employee": sorted(
                [{"seller_id": k[0], "seller": k[1], **{m: round(v, 2) if isinstance(v, float) else v for m, v in r.items()}} for k, r in staff.items()],
                key=lambda r: -r["revenue"],
            ),
            "by_payment": [{"method": m, **{k: round(v, 2) if isinstance(v, float) else v for k, v in r.items()}} for m, r in payments.items()],
            "top_products": sorted(
                [{"name": n, "quantity": r["quantity"], "revenue": round(r["revenue"], 2)} for n, r in products.items()],
                key=lambda r: -r["revenue"],
            )[:8],
            "low_stock": [p.to_dict(include_cost=True) for p in low_stock],
        }
    )


@bp.get("/audit")
@login_required(roles=["owner"])
def audit_log():
    query = AuditLog.query
    if request.args.get("action"):
        query = query.filter(AuditLog.action.like(request.args["action"] + "%"))
    if request.args.get("user_id"):
        query = query.filter(AuditLog.user_id == whole(request.args["user_id"], "User", 1))
    rows = query.order_by(AuditLog.id.desc()).limit(300).all()
    return jsonify([r.to_dict() for r in rows])