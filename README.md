# Electro Shop: sales and stock prototype

A small web system for an electronics shop. It ends the "who sold what, at what price" argument by giving every sale, price change and stock movement a name and a time.

Built from the `Mpesa-API` project (Flask, SQLAlchemy, JWT, roles, sales tied to a seller), reshaped for a shop counter.

## Run it

```powershell
python -m venv venv
.\venv\Scripts\pip install -r requirements.txt
.\venv\Scripts\python seed.py --reset      # demo data
.\venv\Scripts\python app.py               # http://127.0.0.1:5000
```

Copy `.env.example` to `.env` and set `JWT_SECRET_KEY` before using it for real.
To open it from a phone on the same Wi-Fi: `$env:HOST="0.0.0.0"; .\venv\Scripts\python app.py`.

Demo logins: `owner / owner123`, `brian / brian123`, `faith / faith123`.

## What it does

| Problem | How the system handles it |
|---|---|
| "I never sold it at that price" | Every sale stores who sold it, when, the list price and the price charged. Receipts are never edited or deleted, only voided by the owner with a reason. |
| Employees quietly discounting | Any price different from the list price needs a written reason and is flagged. Employees cannot go below the lowest price the owner set. The owner sees each person's discounts. |
| M-Pesa money that does not match sales | An M-Pesa sale needs the transaction code, and a code can only be used once. |
| Stock that does not add up | Stock is never typed over. Every sale, restock, count correction and void is a line in a ledger with who did it. Only the owner can add or correct stock. |
| Fake or repeated serial numbers | Products such as TVs and fridges need a serial number per unit, and a serial can only be sold once. |
| "Who changed the price?" | An audit log records price edits, stock changes, voids, staff changes and failed sign-ins. Nobody can edit it. |

Employees see their own sales and the price list (no buying prices). The owner sees everything, plus profit.

## Ask the shop

The owner has an **Ask** tab for questions such as "What did we sell most this week?". It uses Google's Gemini with function calling: the model picks a period and calls read-only tools that run the same code as the dashboard. It never writes SQL or changes data.

To turn it on, get a free key at https://aistudio.google.com and set `GEMINI_API_KEY` in `.env`. The question, product names, staff names and totals are sent to Google. Customer names and phone numbers are not. **On the free tier Google may use what is sent to improve its products, so use demo data only**; a real shop should use the paid tier.

Test it without a key: `python tests/assistant_test.py`

## Demo script (5 minutes)

1. Sign in as `faith`, sell a TV at a lower price (a reason is required). Try a price below the lowest allowed: it is refused.
2. Sell something with M-Pesa, then try to reuse the same code.
3. Sign in as `owner`. The dashboard shows revenue, profit, discounts given, and a per-employee table. Click an employee to see their sales.
4. Open Sales, tick "Price changed only", and expand a sale to see list price against sold price and the reason.
5. Void a sale: the items return to stock. Open Audit log to see it all recorded.

## Not in this prototype (next steps)

- M-Pesa STK push / till statement import (the original `Mpesa-API` has STK push code to reuse)
- Receipts by SMS or WhatsApp, barcode scanning, multiple shop branches
- Returns with refunds, supplier and purchase-order tracking
- Login rate limiting and HTTPS (needed before it goes on the internet)
- Moving from SQLite to PostgreSQL or MySQL when the shop is ready (set `DATABASE_URL`)
