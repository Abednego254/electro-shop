"""Answers the owner's questions about the shop in plain English.

The model never touches the database. It can only call the two read-only tools below, so every
figure in an answer comes from the same code that draws the dashboard.
"""
import os
from datetime import timedelta

import httpx2 as httpx
from flask import current_app
from google import genai
from google.genai import errors, types

from .helpers import ApiError, local_range
from .models import Product, Sale, utcnow
from .routes.report_routes import build_summary

DEFAULT_MODEL = "gemini-3.5-flash-lite"
MAX_TURNS = 6
UNAVAILABLE = "The assistant is not available right now. Check that its API key is set."
BUSY = "The AI service is busy or slow to answer. Please try again in a minute."

SYSTEM = """You answer questions from the owner of a small electronics shop in Kenya.
Today is {today}. Money is in Kenya shillings (KES).
Get every figure from the tools. If they cannot answer the question, say so plainly and do not guess.
"This week" means the last 7 days including today, and "this month" the last 30 days, as on the dashboard.
Do not state the dates of the period: they are added after your answer.
Answer in a few short sentences of plain text, without Markdown."""

TOOLS = [
    types.FunctionDeclaration(
        name="sales_summary",
        description="Totals for a period: revenue, profit, discounts, sales per employee and per payment method, "
        "and the best selling products by revenue. Call it once per period when comparing periods.",
        parameters_json_schema={
            "type": "object",
            "properties": {
                "date_from": {"type": "string", "description": "First day, YYYY-MM-DD"},
                "date_to": {"type": "string", "description": "Last day, included, YYYY-MM-DD"},
            },
            "required": ["date_from", "date_to"],
        },
    ),
    types.FunctionDeclaration(
        name="recent_sales",
        description="The 10 latest completed sales, newest first, with the time, seller and items of each. "
        "Use it for questions about the last or latest sales.",
        parameters_json_schema={"type": "object", "properties": {}},
    ),
    types.FunctionDeclaration(
        name="stock_levels",
        description="Current stock, reorder level and selling price of every product on sale.",
        parameters_json_schema={"type": "object", "properties": {}},
    ),
]


def run_tool(name, args):
    if name == "sales_summary":
        return build_summary(*local_range(args.get("date_from"), args.get("date_to")))
    if name == "recent_sales":
        offset = timedelta(hours=current_app.config["TZ_OFFSET_HOURS"])
        sales = Sale.query.filter(Sale.status == "completed").order_by(Sale.created_at.desc()).limit(10).all()
        return [
            {
                "receipt_no": s.receipt_no,
                "sold_at": (s.created_at + offset).strftime("%Y-%m-%d %H:%M"),
                "seller": s.seller.full_name,
                "total": float(s.total),
                "items": [{"product": i.product_name, "quantity": i.quantity, "unit_price": float(i.unit_price)} for i in s.items],
            }
            for s in sales
        ]
    if name == "stock_levels":
        products = Product.query.filter(Product.is_active.is_(True)).order_by(Product.name).all()
        return [
            {"name": p.name, "stock": p.stock, "reorder_level": p.reorder_level, "sell_price": float(p.sell_price)}
            for p in products
        ]
    raise ApiError(f"Unknown tool {name}")


def ask(question, client=None):
    today = (utcnow() + timedelta(hours=current_app.config["TZ_OFFSET_HOURS"])).strftime("%A %Y-%m-%d")
    config = types.GenerateContentConfig(system_instruction=SYSTEM.format(today=today), tools=[types.Tool(function_declarations=TOOLS)])
    contents = [types.Content(role="user", parts=[types.Part(text=question)])]
    periods = []
    try:
        client = client or genai.Client(http_options=types.HttpOptions(timeout=60_000))
        for _ in range(MAX_TURNS):
            response = client.models.generate_content(
                model=os.getenv("ASSISTANT_MODEL", DEFAULT_MODEL), contents=contents, config=config
            )
            if not response.function_calls:
                if response.text:
                    answer = response.text.strip()
                    if periods:
                        # Written here, not by the model, so the dates are always the ones that were looked up.
                        answer += "\n\nRecords used: " + "; ".join(dict.fromkeys(periods)) + "."
                    return answer
                current_app.logger.warning("Assistant gave no answer: %s", response)
                break
            # Sent back exactly as received: it carries signatures the model needs on the next turn.
            contents.append(response.candidates[0].content)
            results = []
            for call in response.function_calls:
                try:
                    result = {"result": run_tool(call.name, call.args or {})}
                    if call.name == "sales_summary":
                        periods.append(f"{call.args['date_from']} to {call.args['date_to']}")
                except ApiError as err:
                    result = {"error": err.message}
                results.append(types.Part(function_response=types.FunctionResponse(id=call.id, name=call.name, response=result)))
            contents.append(types.Content(role="user", parts=results))
    except errors.APIError as err:
        current_app.logger.exception("Assistant request failed")
        if err.code == 429:
            raise ApiError("The free question limit has been reached. Please try again later.", 429)
        raise ApiError(BUSY if err.code >= 500 else UNAVAILABLE, 503)
    except httpx.HTTPError:
        current_app.logger.exception("Assistant request failed")
        raise ApiError(BUSY, 503)
    except ValueError:
        # The SDK raises ValueError when no API key is set.
        current_app.logger.exception("Assistant request failed")
        raise ApiError(UNAVAILABLE, 503)
    raise ApiError("I could not answer that. Try asking in a simpler way.", 502)
