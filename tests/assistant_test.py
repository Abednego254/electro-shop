"""Checks the Ask feature with a stand-in for the model, so it needs no API key and costs nothing.

Run from the project folder:  python tests/assistant_test.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from google.genai import errors, types  # noqa: E402

from backend import create_app  # noqa: E402
from backend.extensions import db  # noqa: E402
from backend.models import Product, User, utcnow  # noqa: E402
from backend.services import create_sale  # noqa: E402


class FakeModel:
    """Returns the scripted replies in order and remembers what it was sent."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []
        self.models = self

    def generate_content(self, **request):
        self.requests.append({**request, "contents": list(request["contents"])})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def reply_with(*parts):
    return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(role="model", parts=list(parts)))])


def says(words):
    return reply_with(types.Part(text=words))


def uses(name, **args):
    return reply_with(types.Part(function_call=types.FunctionCall(id="t1", name=name, args=args)))


app = create_app({"SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:", "JWT_SECRET_KEY": "test-secret-0123456789abcdef0123456789", "TESTING": True})

with app.app_context():
    owner_user = User(username="owner", full_name="Owner", role="owner")
    brian = User(username="brian", full_name="Brian", role="employee")
    for u in (owner_user, brian):
        u.set_password("pass1234")
        db.session.add(u)
    bulb = Product(sku="BULB", name="Bulb", buy_price=300, sell_price=500, min_price=450, stock=10)
    db.session.add(bulb)
    db.session.commit()
    create_sale(brian, {"payment_method": "cash", "customer_name": "Jane Customer", "customer_phone": "0700000000",
                        "items": [{"product_id": bulb.id, "quantity": 3}]})
    today = utcnow().date().isoformat()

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
    return {"Authorization": "Bearer " + r.get_json()["access_token"]}


owner, employee = login("owner"), login("brian")


def ask(question, *replies, headers=None):
    model = FakeModel(*replies)
    app.config["ASSISTANT_CLIENT"] = model
    r = client.post("/api/assistant/ask", headers=headers or owner, json={"question": question})
    return r.status_code, r.get_json(), model


def tool_result(model):
    return model.requests[1]["contents"][-1].parts[0].function_response.response


check("an employee cannot use the assistant", ask("What sold?", says("x"), headers=employee)[0] == 403)
check("an empty question is refused", ask("  ", says("x"))[0] == 400)

status, body, model = ask("What sold today?", uses("sales_summary", date_from=today, date_to=today), says("Bulbs."))
check("the answer ends with the dates really looked up", status == 200 and body["answer"] == f"Bulbs.\n\nRecords used: {today} to {today}.", body)
sent = tool_result(model)["result"]
check("the model gets real figures from the database", sent["revenue"] == 1500 and sent["top_products"][0]["name"] == "Bulb", sent)
check("customer details are never sent", "Jane" not in str(model.requests) and "0700000000" not in str(model.requests))

status, body, model = ask("Stock?", uses("stock_levels"), says("7 bulbs."))
check("stock levels reflect the sale", tool_result(model)["result"][0]["stock"] == 7)

status, body, model = ask("Last sale?", uses("recent_sales"), says("Bulbs."))
latest = tool_result(model)["result"][0]
check("the latest sale is available, without customer details", latest["items"][0]["product"] == "Bulb" and "Jane" not in str(latest), latest)

status, body, model = ask("Bad dates?", uses("sales_summary", date_from="yesterday", date_to=today), says("Sorry."))
check("a bad tool argument goes back to the model as an error", status == 200 and "error" in tool_result(model))

check("an empty reply gives a clear message", ask("Hello?", types.GenerateContentResponse(candidates=[]))[0] == 502)
check("a model that never finishes is stopped", ask("Loop?", *[uses("stock_levels")] * 6)[0] == 502)
status, body, _ = ask("Offline?", errors.APIError(500, {"error": {"message": "boom"}}))
check("an API failure does not leak details", status == 503 and "boom" not in body["error"], body)

check("the free limit is explained", ask("Busy?", errors.APIError(429, {"error": {"message": "quota"}}))[0] == 429)

trail = client.get("/api/reports/audit?action=assistant", headers=owner).get_json()
check("answered questions are in the audit log", any(a["detail"]["question"] == "Stock?" for a in trail), trail)

print(f"\nAll {passed} checks passed.")
