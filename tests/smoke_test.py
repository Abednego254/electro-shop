"""Checks the shop rules end to end against a throwaway in-memory database.

Run from the project folder:  python tests/smoke_test.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend import create_app  # noqa: E402
from backend.extensions import db  # noqa: E402
from backend.models import User  # noqa: E402

app = create_app({"SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:", "JWT_SECRET_KEY": "test-secret-0123456789abcdef0123456789", "TESTING": True})

with app.app_context():
    for username, role in (("owner", "owner"), ("brian", "employee"), ("faith", "employee")):
        u = User(username=username, full_name=username.title(), role=role)
        u.set_password("pass1234")
        db.session.add(u)
    db.session.commit()

client = app.test_client()
passed = 0


def check(name, condition, extra=""):
    global passed
    if not condition:
        print(f"FAIL  {name} {extra}")
        sys.exit(1)
    passed += 1
    print(f"ok    {name}")


def login(username):
    r = client.post("/api/auth/login", json={"username": username, "password": "pass1234"})
    assert r.status_code == 200, r.get_json()
    return {"Authorization": "Bearer " + r.get_json()["access_token"]}


def call(method, path, headers=None, **kw):
    r = getattr(client, method)(path, headers=headers, **kw)
    return r.status_code, r.get_json()


def sale(headers, items, **extra):
    return call("post", "/api/sales", headers, json={"payment_method": "cash", "items": items, **extra})


def stock_of(product_id):
    return next(p["stock"] for p in call("get", "/api/products", owner)[1] if p["id"] == product_id)


check("wrong password is refused", client.post("/api/auth/login", json={"username": "brian", "password": "nope"}).status_code == 401)
check("no token is refused", call("get", "/api/products")[0] == 401)

owner, brian, faith = login("owner"), login("brian"), login("faith")

check("employee cannot add a product", call("post", "/api/products", brian, json={"sku": "X", "name": "X", "sell_price": 100})[0] == 403)

status, tv = call("post", "/api/products", owner, json={"sku": "tv-1", "name": "TV 43", "buy_price": 20000, "sell_price": 30000, "min_price": 28000, "stock": 5, "tracks_serial": True})
check("owner adds a serial-tracked product", status == 201 and tv["stock"] == 5)
status, bulb = call("post", "/api/products", owner, json={"sku": "bulb", "name": "Bulb", "buy_price": 300, "sell_price": 500, "min_price": 450, "stock": 10})
check("owner adds a plain product", status == 201)

status, prods = call("get", "/api/products", brian)
check("employee does not see buying prices", status == 200 and all("buy_price" not in p and "min_price" not in p for p in prods))
status, prods = call("get", "/api/products", owner)
check("owner sees buying prices", all("buy_price" in p for p in prods))

status, s1 = sale(brian, [{"product_id": bulb["id"], "quantity": 2}])
check("sale at list price works", status == 201 and s1["total"] == 1000 and s1["receipt_no"].startswith("R") and not s1["flagged"])
check("stock drops after a sale", stock_of(bulb["id"]) == 8)

status, body = sale(brian, [{"product_id": bulb["id"], "unit_price": 480}])
check("changing the price needs a reason", status == 400, body)
status, s2 = sale(brian, [{"product_id": bulb["id"], "unit_price": 480, "price_reason": "regular customer"}])
check("price change with a reason is recorded and flagged", status == 201 and s2["flagged"] and s2["items"][0]["list_price"] == 500 and s2["items"][0]["unit_price"] == 480)
status, body = sale(brian, [{"product_id": bulb["id"], "unit_price": 100, "price_reason": "just because"}])
check("employee cannot go below the lowest price", status == 403, body)
status, s3 = sale(owner, [{"product_id": bulb["id"], "unit_price": 400, "price_reason": "owner approved clearance"}])
check("owner can go below the lowest price", status == 201)

status, body = sale(brian, [{"product_id": bulb["id"], "quantity": 999}])
check("cannot sell more than is in stock", status == 409, body)

status, body = call("post", "/api/sales", brian, json={"payment_method": "mpesa", "items": [{"product_id": bulb["id"]}]})
check("M-Pesa sale needs a code", status == 400, body)
status, m1 = call("post", "/api/sales", brian, json={"payment_method": "mpesa", "mpesa_ref": "slk4t9x2qa", "items": [{"product_id": bulb["id"]}]})
check("M-Pesa sale with a code works (code upper-cased)", status == 201 and m1["mpesa_ref"] == "SLK4T9X2QA")
status, body = call("post", "/api/sales", faith, json={"payment_method": "mpesa", "mpesa_ref": "SLK4T9X2QA", "items": [{"product_id": bulb["id"]}]})
check("the same M-Pesa code cannot be reused", status == 409, body)

status, body = sale(brian, [{"product_id": tv["id"]}])
check("serial product needs a serial number", status == 400, body)
status, t1 = sale(brian, [{"product_id": tv["id"], "serial_number": "sn-001"}])
check("serial product sells with a serial", status == 201 and t1["items"][0]["serial_number"] == "SN-001")
status, body = sale(faith, [{"product_id": tv["id"], "serial_number": "SN-001"}])
check("a serial number can only be sold once", status == 409, body)
status, body = sale(faith, [{"product_id": tv["id"], "serial_number": "SN-002"}, {"product_id": tv["id"], "serial_number": "SN-002"}])
check("the same serial twice in one sale is refused", status == 409, body)

status, mine = call("get", "/api/sales", faith)
check("an employee only sees their own sales", status == 200 and all(s["seller"] == "Faith" for s in mine))
status, allsales = call("get", "/api/sales", owner)
check("the owner sees every sale", len({s["seller"] for s in allsales}) >= 2)
check("an employee cannot open someone else's receipt", call("get", f"/api/sales/{s1['id']}", faith)[0] == 404)
check("employee cannot read reports", call("get", "/api/reports/summary", brian)[0] == 403)
check("employee cannot read the audit log", call("get", "/api/reports/audit", brian)[0] == 403)
check("employee cannot void", call("post", f"/api/sales/{s2['id']}/void", brian, json={"reason": "oops"})[0] == 403)

tv_before = stock_of(tv["id"])
status, body = call("post", f"/api/sales/{t1['id']}/void", owner, json={})
check("voiding needs a reason", status == 400, body)
status, voided = call("post", f"/api/sales/{t1['id']}/void", owner, json={"reason": "customer returned it"})
check("owner voids a sale and stock comes back", status == 200 and voided["status"] == "voided" and stock_of(tv["id"]) == tv_before + 1)
check("a voided sale cannot be voided twice", call("post", f"/api/sales/{t1['id']}/void", owner, json={"reason": "again"})[0] == 409)
status, again = sale(faith, [{"product_id": tv["id"], "serial_number": "SN-001"}])
check("a voided sale frees its serial number", status == 201, again)

status, summary = call("get", "/api/reports/summary", owner)
check("summary counts completed sales and flags", status == 200 and summary["flagged_count"] >= 2 and summary["discount_given"] > 0, summary)
names = {e["seller"] for e in summary["by_employee"]}
check("summary breaks sales down by employee", {"Brian", "Faith", "Owner"} <= names, names)

status, body = call("post", f"/api/products/{bulb['id']}/adjust", owner, json={"new_stock": 3, "reason": "two broken"})
check("owner can correct stock with a reason", status == 200 and body["stock"] == 3)
check("employee cannot correct stock", call("post", f"/api/products/{bulb['id']}/adjust", brian, json={"new_stock": 99, "reason": "free"})[0] == 403)
status, moves = call("get", f"/api/products/movements?product_id={bulb['id']}", owner)
check("the stock ledger records every change with a name", status == 200 and moves and all(m["user"] for m in moves))
check("ledger balances never go negative", all(m["balance_after"] >= 0 for m in moves))

status, body = call("put", f"/api/products/{bulb['id']}", owner, json={"sell_price": 600, "min_price": 500})
check("owner changes a price", status == 200, body)
status, trail = call("get", "/api/reports/audit?action=product", owner)
update = [a for a in trail if a["action"] == "product.update"]
check("the price change is in the audit log with old and new values", update and update[0]["detail"]["changes"]["sell_price"] == {"from": 500.0, "to": 600.0}, trail)
check("an old sale keeps its original price", call("get", f"/api/sales/{s1['id']}", owner)[1]["items"][0]["list_price"] == 500)

staff = call("get", "/api/staff", owner)[1]
faith_id = next(u["id"] for u in staff if u["username"] == "faith")
owner_id = next(u["id"] for u in staff if u["username"] == "owner")
check("owner disables an employee", call("put", f"/api/staff/{faith_id}", owner, json={"is_active": False})[0] == 200)
check("a disabled employee's token stops working at once", call("get", "/api/products", faith)[0] == 401)
check("a disabled employee cannot log in", client.post("/api/auth/login", json={"username": "faith", "password": "pass1234"}).status_code == 403)
check("the last owner cannot be disabled", call("put", f"/api/staff/{owner_id}", owner, json={"is_active": False})[0] == 400)

check("failed sign-ins are logged", len(call("get", "/api/reports/audit?action=login.failed", owner)[1]) >= 1)

print(f"\nAll {passed} checks passed.")