from decimal import Decimal

from .extensions import db
from .helpers import ApiError, audit, money, move_stock, text, whole
from .models import Product, Sale, SaleItem, utcnow

PAYMENT_METHODS = ("cash", "mpesa", "card")


def create_sale(user, data, at=None):
    """Validate and record a sale, take the stock, and write the audit trail, all in one transaction."""
    method = str(data.get("payment_method") or "").lower()
    if method not in PAYMENT_METHODS:
        raise ApiError("Choose a payment method: cash, M-Pesa or card")

    mpesa_ref = None
    if method == "mpesa":
        mpesa_ref = text(data.get("mpesa_ref"), "The M-Pesa transaction code", max_len=30, min_len=6).upper()
        used = Sale.query.filter_by(mpesa_ref=mpesa_ref).first()
        if used:
            raise ApiError(f"M-Pesa code {mpesa_ref} was already used on receipt {used.receipt_no}", 409)

    lines = data.get("items") or []
    if not lines:
        raise ApiError("Add at least one item to the sale")

    sale = Sale(
        seller_id=user.id,
        payment_method=method,
        mpesa_ref=mpesa_ref,
        customer_name=text(data.get("customer_name"), "Customer name", required=False, max_len=120),
        customer_phone=text(data.get("customer_phone"), "Customer phone", required=False, max_len=30),
        total=Decimal("0"),
        created_at=at or utcnow(),
    )

    taken = {}
    serials_in_cart = set()
    total = Decimal("0")

    for line in lines:
        product = db.session.get(Product, whole(line.get("product_id"), "Product", 1))
        if not product or not product.is_active:
            raise ApiError("One of the products is no longer sold")

        qty = whole(line.get("quantity", 1), "Quantity", 1)
        taken[product.id] = taken.get(product.id, 0) + qty
        if taken[product.id] > product.stock:
            raise ApiError(f"Only {product.stock} of {product.name} left in stock", 409)

        raw_price = line.get("unit_price")
        unit_price = product.sell_price if raw_price in (None, "") else money(raw_price, "Price")
        reason = None
        if unit_price != product.sell_price:
            reason = text(line.get("price_reason"), f"A reason for changing the price of {product.name}", max_len=255, min_len=3)
            if user.role != "owner" and unit_price < product.min_price:
                raise ApiError(
                    f"{product.name} cannot be sold below KES {product.min_price:,.0f}. Ask the owner to approve a lower price.",
                    403,
                )

        serial = text(line.get("serial_number"), "Serial number", required=False, max_len=60)
        if product.tracks_serial:
            if qty != 1 or not serial:
                raise ApiError(f"{product.name} needs a serial number, one line per unit")
            serial = serial.upper()
            key = (product.id, serial)
            sold_before = (
                SaleItem.query.join(Sale)
                .filter(SaleItem.product_id == product.id, SaleItem.serial_number == serial, Sale.status == "completed")
                .first()
            )
            if key in serials_in_cart or sold_before:
                raise ApiError(f"Serial number {serial} has already been sold", 409)
            serials_in_cart.add(key)
        else:
            serial = None

        sale.items.append(
            SaleItem(
                product_id=product.id,
                product_name=product.name,
                quantity=qty,
                list_price=product.sell_price,
                unit_price=unit_price,
                buy_price=product.buy_price,
                price_reason=reason,
                serial_number=serial,
            )
        )
        total += unit_price * qty

    sale.total = total
    db.session.add(sale)
    db.session.flush()
    sale.receipt_no = f"R{sale.id:05d}"

    for product_id, qty in taken.items():
        move_stock(user, db.session.get(Product, product_id), -qty, "sale", reference=sale.receipt_no, at=at)

    changed = [
        {"product": i.product_name, "list": float(i.list_price), "sold": float(i.unit_price), "reason": i.price_reason}
        for i in sale.items
        if i.price_changed
    ]
    audit(
        user,
        "sale.create",
        "sale",
        sale.id,
        {"receipt": sale.receipt_no, "total": float(total), "method": method, "price_changes": changed},
        at=at,
    )
    db.session.commit()
    return sale


def void_sale(user, sale, reason):
    if sale.status != "completed":
        raise ApiError("This sale was already voided", 409)
    reason = text(reason, "A reason for voiding", max_len=255, min_len=3)

    sale.status = "voided"
    sale.void_reason = reason
    sale.voided_by_id = user.id
    sale.voided_at = utcnow()
    for item in sale.items:
        product = db.session.get(Product, item.product_id)
        move_stock(user, product, item.quantity, "void", reference=sale.receipt_no, note=reason)

    audit(user, "sale.void", "sale", sale.id, {"receipt": sale.receipt_no, "total": float(sale.total), "reason": reason})
    db.session.commit()
    return sale