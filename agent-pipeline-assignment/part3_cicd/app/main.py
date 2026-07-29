"""Minimal sample app so the CI/CD pipeline has something real to lint/test/deploy.
Not the focus of the assignment -- the workflow file is."""
from flask import Flask, jsonify

app = Flask(__name__)


def get_order_status(order_id: str) -> dict:
    if not order_id or not order_id.startswith("ORD-"):
        raise ValueError("invalid order_id")
    return {"order_id": order_id, "status": "in_transit"}


@app.get("/health")
def health():
    return jsonify({"status": "ok"})


@app.get("/orders/<order_id>")
def order_status(order_id):
    return jsonify(get_order_status(order_id))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)
