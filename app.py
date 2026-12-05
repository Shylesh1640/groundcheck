"""Web wrapper around groundcheck: serves the UI and a small JSON API."""
import json
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

from groundcheck import check

BASE = Path(__file__).parent
MAX_CHARS = 20_000

app = Flask(__name__, static_folder=str(BASE / "static"), static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 100 * 1024


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/api/examples")
def examples():
    policy = (BASE / "examples" / "policy.txt").read_text(encoding="utf-8").strip()
    cases = json.loads((BASE / "examples" / "cases.json").read_text(encoding="utf-8"))
    return jsonify({"policy": policy,
                    "cases": [{"name": c["name"], "answer": c["answer"]} for c in cases]})


@app.post("/api/check")
def api_check():
    body = request.get_json(silent=True) or {}
    reference = str(body.get("reference", "")).strip()
    answer = str(body.get("answer", "")).strip()
    if not reference or not answer:
        return jsonify(error="Add both a policy and an answer to check."), 400
    if len(reference) > MAX_CHARS or len(answer) > MAX_CHARS:
        return jsonify(error=f"Each text can be up to {MAX_CHARS:,} characters."), 413

    result = check(reference, answer).to_dict()
    cursor = 0  # character offsets let the UI mark claims inside the original answer
    for claim in result["claims"]:
        i = answer.find(claim["claim"], cursor)
        claim["start"], claim["end"] = (i, i + len(claim["claim"])) if i >= 0 else (-1, -1)
        if i >= 0:
            cursor = i + len(claim["claim"])
    return jsonify(result)


if __name__ == "__main__":
    app.run(debug=True, port=8000)
