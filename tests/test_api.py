"""Tests the real web addresses, the way an outside program would use them."""
from fastapi.testclient import TestClient

import main
import seed

client = TestClient(main.app)


def test_order_through_the_web_api():
    assert client.get("/api/cart").status_code == 401  # no token

    body = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
    token = client.post("/api/eval/token", json=body).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    assert client.get("/api/profile", headers=headers).json()["diet"] == "veg"
    cart = client.post("/api/cart", json={"dish_id": "D0001"}, headers=headers).json()
    assert cart["total"] == 343
    preview = client.post("/api/orders/preview", headers=headers).json()
    order = client.post("/api/orders", headers=headers,
                        json={"confirmation_id": preview["confirmation_id"]}).json()
    assert order["status"] == "PLACED"
    tracked = client.get(f"/api/orders/{order['order_id']}", headers=headers).json()
    assert tracked["total"] == 343


def test_broken_rules_return_a_clear_error():
    response = client.post("/api/eval/token", json={"diet": "veg", "city": "Goa"})
    assert response.status_code == 400
    assert "deliver" in response.json()["error"]


def test_sign_up_then_log_in():
    body = {"email": "a@b.com", "password": "long-password", "city": "Pune"}
    assert client.post("/api/signup", json=body).json()["token"]
    assert client.post("/api/login", json=body).json()["token"]


def test_demo_logins_work_and_can_be_seeded_twice():
    seed.seed_demo_users()
    seed.seed_demo_users()
    for email in seed.DEMO_USERS:
        body = {"email": email, "password": seed.DEMO_PASSWORD}
        assert client.post("/api/login", json=body).json()["token"]
