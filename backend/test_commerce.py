"""Commerce API tests for Auth, Profile updates, Search/ETA filters, Closed rules, and Order Lifecycle."""

from __future__ import annotations

import sqlite3
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from db import DB_PATH
from guardrails import calculate_eta_minutes
from main import app


def run_tests() -> None:
    conn = sqlite3.connect(DB_PATH)
    closed_dish_id = conn.execute(
        "SELECT d.id FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id "
        "WHERE r.is_open=0 AND d.veg_type='veg' LIMIT 1"
    ).fetchone()[0]
    safe_dish_id = conn.execute(
        "SELECT d.id FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id "
        "WHERE r.is_open=1 AND r.city='Bengaluru' AND d.veg_type='veg' "
        "AND LOWER(d.allergens_json) NOT LIKE '%peanut%' LIMIT 1"
    ).fetchone()[0]
    conn.close()

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        # 1. M1 Auth & Profile: signup, login, PUT /api/profile, per-user cart isolation
        email_a = f"usera_{uuid.uuid4().hex[:8]}@test.local"
        email_b = f"userb_{uuid.uuid4().hex[:8]}@test.local"

        signup_a = client.post(
            "/api/auth/signup",
            json={
                "email": email_a,
                "password": "password123",
                "name": "User A",
                "diet": "veg",
                "allergens": ["peanut"],
                "city": "Bengaluru",
                "budget": 500,
                "address": "Indiranagar, Bengaluru",
            },
        )
        assert signup_a.status_code == 200, signup_a.text
        tok_a = signup_a.json()["token"]
        h_a = {"Authorization": f"Bearer {tok_a}"}

        login_a = client.post("/api/auth/login", json={"email": email_a, "password": "password123"})
        assert login_a.status_code == 200 and login_a.json()["user"]["email"] == email_a

        upd_a = client.put(
            "/api/profile",
            headers=h_a,
            json={"name": "User A Updated", "address": "Koramangala, Bengaluru", "budget": 750},
        )
        assert upd_a.status_code == 200, upd_a.text
        assert upd_a.json()["name"] == "User A Updated"
        assert upd_a.json()["address"] == "Koramangala, Bengaluru"
        assert upd_a.json()["budget"] == 750.0

        signup_b = client.post(
            "/api/auth/signup",
            json={
                "email": email_b,
                "password": "password123",
                "name": "User B",
                "diet": "nonveg",
                "allergens": [],
                "city": "Mumbai",
                "budget": 900,
            },
        )
        assert signup_b.status_code == 200
        h_b = {"Authorization": f"Bearer {signup_b.json()['token']}"}

        # Add to User A's cart and verify User B's cart remains isolated & empty
        assert client.post("/api/cart/add", headers=h_a, json={"dish_id": safe_dish_id, "quantity": 1}).status_code == 200
        assert len(client.get("/api/cart", headers=h_a).json()["items"]) == 1
        assert len(client.get("/api/cart", headers=h_b).json()["items"]) == 0

        # 2. M2 Search Filters & Haversine ETA
        rests = client.get(
            "/api/restaurants",
            headers=h_a,
            params={
                "city": "Bengaluru",
                "max_price": 350,
                "min_rating": 4.0,
                "max_eta_minutes": 45,
                "only_open": True,
            },
        )
        assert rests.status_code == 200, rests.text
        rest_list = rests.json()
        assert len(rest_list) > 0
        for r in rest_list:
            assert r["city"] == "Bengaluru"
            assert r["rating"] >= 4.0
            assert r["is_open"] is True
            for d in r["dishes"]:
                assert d["price"] <= 350
                assert d["eta_minutes"] <= 45
                expected_eta = calculate_eta_minutes(d["prep_minutes"], r["lat"], r["lng"], None, None, r["city"])
                assert d["eta_minutes"] == expected_eta

        # 3. M2 Closed Restaurant Rule
        closed_add = client.post("/api/cart/add", headers=h_a, json={"dish_id": closed_dish_id, "quantity": 1})
        assert closed_add.status_code == 400

        # 4. M2 Order Lifecycle Simulator
        prev = client.post("/api/orders/preview", headers=h_a)
        assert prev.status_code == 200, prev.text
        conf_id = prev.json()["confirmation_id"]

        placed = client.post("/api/orders/place", headers=h_a, json={"confirmation_id": conf_id})
        assert placed.status_code == 200, placed.text
        order_id = placed.json()["id"]
        assert placed.json()["status"] == "PLACED"

        # Simulate 60s elapsed -> PREPARING
        c_ord = sqlite3.connect(DB_PATH)
        c_ord.execute(
            "UPDATE orders SET placed_at = ? WHERE id = ?",
            ((datetime.now(timezone.utc) - timedelta(seconds=60)).isoformat(), order_id),
        )
        c_ord.commit()
        c_ord.close()

        tracked = client.get(f"/api/orders/{order_id}", headers=h_a)
        assert tracked.status_code == 200 and tracked.json()["status"] == "PREPARING"

        cancelled = client.post(f"/api/orders/{order_id}/cancel", headers=h_a)
        assert cancelled.status_code == 200 and cancelled.json()["status"] == "CANCELLED"

        # Re-cancelling a cancelled order must fail
        assert client.post(f"/api/orders/{order_id}/cancel", headers=h_a).status_code == 400

    print("ALL_COMMERCE_TESTS_PASSED", f"order_id={order_id}")


if __name__ == "__main__":
    run_tests()
