"""Fills the database with demo data: python seed.py --reset"""
import random
import string
import sys
from datetime import timedelta

from backend import create_app
from backend.extensions import db
from backend.helpers import ApiError, audit, move_stock
from backend.models import Product, User, utcnow
from backend.services import create_sale, void_sale

# sku, name, category, buy, sell, lowest, opening stock, reorder, serial, warranty months
PRODUCTS = [
    ("TV-43S", 'Hisense 43" Smart TV', "Television", 24500, 29500, 27500, 6, 2, True, 12),
    ("TV-32D", 'Vitron 32" Digital TV', "Television", 11800, 14500, 13500, 8, 2, True, 12),
    ("FR-200", "Ramtons 200L Fridge", "Appliances", 21000, 26500, 24500, 4, 2, True, 12),
    ("MW-20L", "Microwave Oven 20L", "Appliances", 6200, 8500, 7600, 7, 2, True, 12),
    ("BL-15", "Blender 1.5L", "Kitchen", 1450, 2300, 1900, 12, 4, False, 6),
    ("KT-18", "Electric Kettle 1.8L", "Kitchen", 780, 1350, 1100, 15, 5, False, 6),
    ("IR-DRY", "Dry Iron Box", "Kitchen", 620, 1100, 900, 14, 4, False, 6),
    ("RC-18", "Rice Cooker 1.8L", "Kitchen", 2300, 3400, 2900, 9, 3, False, 6),
    ("LED-9W", "LED Bulb 9W (Pack of 4)", "Lighting", 280, 520, 450, 40, 10, False, 0),
    ("EXT-5", "5-Way Extension Cable 3m", "Electrical", 360, 650, 550, 30, 8, False, 0),
    ("SKT-13", "13A Double Socket", "Electrical", 140, 280, 240, 50, 12, False, 0),
    ("SOL-100", "100W Solar Panel", "Solar", 6800, 9200, 8400, 8, 3, True, 24),
    ("BAT-100", "100Ah Deep Cycle Battery", "Solar", 13500, 17500, 16000, 5, 2, True, 12),
    ("CCTV-4", "CCTV 4-Camera Kit", "Security", 14500, 19500, 17500, 5, 2, True, 12),
    ("RTR-AC", "Dual-Band Wi-Fi Router", "Networking", 2100, 3200, 2800, 10, 3, True, 12),
    ("CHG-FAST", "Fast Phone Charger 25W", "Accessories", 350, 750, 600, 25, 8, False, 3),
]

STAFF = [
    ("owner", "Mama Wanjiru", "owner", "owner123"),
    ("brian", "Brian Otieno", "employee", "brian123"),
    ("faith", "Faith Mwende", "employee", "faith123"),
]


def seed(reset=False):
    app = create_app()
    with app.app_context():
        if reset:
            db.drop_all()
            db.create_all()
        elif User.query.first():
            print("The database already has data. Use --reset to start over.")
            return

        users = {}
        for username, name, role, password in STAFF:
            user = User(username=username, full_name=name, role=role)
            user.set_password(password)
            db.session.add(user)
            users[username] = user
        db.session.flush()
        owner = users["owner"]

        rng = random.Random(7)
        start = utcnow() - timedelta(days=6, hours=2)

        products = []
        for sku, name, category, buy, sell, floor, stock, reorder, serial, warranty in PRODUCTS:
            product = Product(
                sku=sku, name=name, category=category, buy_price=buy, sell_price=sell, min_price=floor,
                stock=0, reorder_level=reorder, tracks_serial=serial, warranty_months=warranty,
            )
            db.session.add(product)
            db.session.flush()
            move_stock(owner, product, stock * 3, "restock", note="Opening stock", at=start)
            products.append(product)
        audit(owner, "product.create", "product", None, {"count": len(products), "note": "Demo catalogue"}, at=start)
        db.session.commit()

        serial_counter = 1000
        sold_receipts = []
        for day in range(7):
            for _ in range(rng.randint(4, 7)):
                when = start + timedelta(days=day, hours=rng.randint(1, 9), minutes=rng.randint(0, 59))
                if when > utcnow():
                    continue
                seller = users[rng.choice(["brian", "faith"])]
                lines = []
                for product in rng.sample(products, rng.randint(1, 3)):
                    line = {"product_id": product.id, "quantity": 1 if product.tracks_serial else rng.randint(1, 3)}
                    if product.tracks_serial:
                        serial_counter += 1
                        line["serial_number"] = f"{product.sku}-{serial_counter}"
                    if rng.random() < 0.18:
                        low, high = float(product.min_price), float(product.sell_price)
                        line["unit_price"] = round(rng.uniform(low, high - 50), -1)
                        line["price_reason"] = rng.choice(["Regular customer", "Bought two items", "Matched competitor price"])
                    lines.append(line)

                method = rng.choice(["cash", "mpesa", "mpesa", "card"])
                payload = {"payment_method": method, "items": lines}
                if method == "mpesa":
                    payload["mpesa_ref"] = "S" + "".join(rng.choices(string.ascii_uppercase + string.digits, k=9))
                try:
                    sale = create_sale(seller, payload, at=when)
                except ApiError as err:
                    print("skipped a demo sale:", err.message)
                    db.session.rollback()
                    continue
                sold_receipts.append(sale)

        if sold_receipts:
            void_sale(owner, sold_receipts[len(sold_receipts) // 2], "Customer returned the items the same day")

        print(f"Seeded {len(products)} products and {len(sold_receipts)} sales.")
        print("Logins:  owner/owner123   brian/brian123   faith/faith123")


if __name__ == "__main__":
    seed(reset="--reset" in sys.argv)