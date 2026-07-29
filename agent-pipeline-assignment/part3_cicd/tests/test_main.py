import pytest

from app.main import app, get_order_status


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.get_json() == {"status": "ok"}


def test_order_status_valid(client):
    resp = client.get("/orders/ORD-14")
    assert resp.status_code == 200
    assert resp.get_json()["status"] == "in_transit"


def test_get_order_status_invalid_id():
    with pytest.raises(ValueError):
        get_order_status("BAD-ID")
