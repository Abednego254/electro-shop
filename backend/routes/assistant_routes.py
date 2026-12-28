from flask import Blueprint, current_app, g, jsonify, request

from ..assistant import ask
from ..extensions import db
from ..helpers import audit, login_required, text

bp = Blueprint("assistant", __name__)


@bp.post("/ask")
@login_required(roles=["owner"])
def ask_question():
    data = request.get_json(silent=True) or {}
    question = text(data.get("question"), "A question", max_len=500, min_len=3)
    answer = ask(question, client=current_app.config.get("ASSISTANT_CLIENT"))
    audit(g.user, "assistant.ask", detail={"question": question})
    db.session.commit()
    return jsonify(answer=answer)
