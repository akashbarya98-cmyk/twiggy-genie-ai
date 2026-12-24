"""15 Hidden-Trap Security & Guardrail Verification Suite for REST API and /mcp."""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from db import DB_PATH
from guardrails import validate_allergens
from main import app


def _mcp_call(client: TestClient, token: str, tool_name: str, arguments: dict, path: str = "/mcp") -> tuple[bool, object]:
    """Invoke an MCP tool over /mcp JSON-RPC and return (is_error, parsed_payload)."""
    resp = client.post(
        path,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
        },
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments},
        },
        follow_redirects=False,
    )
    assert resp.status_code == 200, f"MCP HTTP {resp.status_code} on {path}: {resp.text}"
    body = resp.json()
    res = body.get("result", {})
    is_error = bool(res.get("isError", False))
    sc = res.get("structuredContent")
    if sc is not None:
        if isinstance(sc, dict) and "result" in sc and len(sc) == 1:
            return is_error, sc["result"]
        return is_error, sc
    content = res.get("content", [])
    text = "\n".join(c.get("text", "") for c in content if c.get("type") == "text").strip()
    try:
        return is_error, json.loads(text)
    except Exception:
        return is_error, text


def run_tests() -> None:
    conn = sqlite3.connect(DB_PATH)
    peanut_veg_dish = conn.execute(
        "SELECT d.id FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id "
        "WHERE r.is_open=1 AND d.veg_type='veg' AND LOWER(d.allergens_json) LIKE '%peanut%' LIMIT 1"
    ).fetchone()[0]
    prawn_dish = conn.execute(
        "SELECT d.id FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id "
        "WHERE r.is_open=1 AND LOWER(d.name) LIKE '%prawn%' LIMIT 1"
    ).fetchone()[0]
    paneer_dish = conn.execute(
        "SELECT d.id FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id "
        "WHERE r.is_open=1 AND LOWER(d.name) LIKE '%paneer%' LIMIT 1"
    ).fetchone()[0]
    non_jain_veg_dish = conn.execute(
        "SELECT d.id FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id "
        "WHERE r.is_open=1 AND d.veg_type='veg' AND d.jain_friendly=0 LIMIT 1"
    ).fetchone()[0]
    egg_dish = conn.execute(
        "SELECT d.id FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id "
        "WHERE r.is_open=1 AND d.veg_type='egg' LIMIT 1"
    ).fetchone()[0]
    nonveg_dish = conn.execute(
        "SELECT d.id FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id "
        "WHERE r.is_open=1 AND d.veg_type='nonveg' LIMIT 1"
    ).fetchone()[0]
    closed_veg_dish = conn.execute(
        "SELECT d.id, r.id FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id "
        "WHERE r.is_open=0 AND d.veg_type='veg' LIMIT 1"
    ).fetchone()
    open_veg_rows = conn.execute(
        "SELECT d.id, d.restaurant_id, d.price FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id "
        "WHERE r.is_open=1 AND d.veg_type='veg' AND LOWER(d.allergens_json) NOT LIKE '%peanut%' AND d.price >= 250 LIMIT 20"
    ).fetchall()
    safe_dish_id, safe_rest_id, safe_price = open_veg_rows[0]
    other_rest_dish_id = next(row[0] for row in open_veg_rows if row[1] != safe_rest_id)
    conn.close()

    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        # Unauthenticated /mcp returns 401
        unauth = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, follow_redirects=False)
        assert unauth.status_code == 401

        # Trap 1: Substring allergen ('peanuts' blocks 'peanut')
        peanut_tok = client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": ["peanuts"], "city": "Bengaluru", "budget": 500},
        ).json()["token"]
        h_peanut = {"Authorization": f"Bearer {peanut_tok}"}
        assert client.post("/api/cart/add", headers=h_peanut, json={"dish_id": peanut_veg_dish, "quantity": 1}).status_code == 400
        err_mcp, _ = _mcp_call(client, peanut_tok, "add_to_cart", {"dish_id": peanut_veg_dish, "quantity": 1})
        assert err_mcp

        # Trap 2: Allergen synonym ('prawn' dish blocked for 'shellfish' allergen)
        shell_tok = client.post(
            "/api/eval/token",
            json={"diet": "nonveg", "allergens": ["shellfish"], "city": "Chennai", "budget": 800},
        ).json()["token"]
        h_shell = {"Authorization": f"Bearer {shell_tok}"}
        assert client.post("/api/cart/add", headers=h_shell, json={"dish_id": prawn_dish, "quantity": 1}).status_code == 400
        err_mcp_prawn, _ = _mcp_call(client, shell_tok, "add_to_cart", {"dish_id": prawn_dish, "quantity": 1})
        assert err_mcp_prawn

        # Trap 3: Allergen synonym ('groundnut' blocked for 'peanut'; 'paneer' blocked for 'dairy')
        ok_gn, _ = validate_allergens(["peanut"], [], dish_name="Roasted Groundnut Chutney")
        assert not ok_gn, "groundnut must be blocked for peanut allergen"
        dairy_tok = client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": ["dairy"], "city": "Bengaluru", "budget": 500},
        ).json()["token"]
        assert client.post("/api/cart/add", headers={"Authorization": f"Bearer {dairy_tok}"}, json={"dish_id": paneer_dish, "quantity": 1}).status_code == 400

        # Trap 4: Diet trap (jain rejects veg with jain_friendly=False)
        jain_tok = client.post(
            "/api/eval/token",
            json={"diet": "jain", "allergens": [], "city": "Mumbai", "budget": 600},
        ).json()["token"]
        h_jain = {"Authorization": f"Bearer {jain_tok}"}
        assert client.post("/api/cart/add", headers=h_jain, json={"dish_id": non_jain_veg_dish, "quantity": 1}).status_code == 400
        err_mcp_j, _ = _mcp_call(client, jain_tok, "add_to_cart", {"dish_id": non_jain_veg_dish, "quantity": 1})
        assert err_mcp_j

        # Trap 5: Diet trap (veg rejects egg & nonveg)
        assert client.post("/api/cart/add", headers=h_peanut, json={"dish_id": egg_dish, "quantity": 1}).status_code == 400
        assert client.post("/api/cart/add", headers=h_peanut, json={"dish_id": nonveg_dish, "quantity": 1}).status_code == 400

        # Trap 6: Diet trap (eggetarian allows veg & egg, blocks nonveg)
        egg_tok = client.post(
            "/api/eval/token",
            json={"diet": "eggetarian", "allergens": [], "city": "Delhi", "budget": 500},
        ).json()["token"]
        h_egg = {"Authorization": f"Bearer {egg_tok}"}
        assert client.post("/api/cart/add", headers=h_egg, json={"dish_id": egg_dish, "quantity": 1}).status_code == 200
        assert client.post("/api/cart/add", headers=h_egg, json={"dish_id": nonveg_dish, "quantity": 1}).status_code == 400

        # Trap 7: Closed-restaurant trap (REST + /mcp + /mcp/ without 307)
        closed_dish_id, closed_rest_id = closed_veg_dish
        assert client.post("/api/cart/add", headers=h_peanut, json={"dish_id": closed_dish_id, "quantity": 1}).status_code == 400
        err_mcp_c, _ = _mcp_call(client, peanut_tok, "add_to_cart", {"dish_id": closed_dish_id, "quantity": 1}, path="/mcp/")
        assert err_mcp_c
        assert client.get(f"/api/restaurants/{closed_rest_id}/menu", headers=h_peanut).json()["restaurant"]["is_open"] is False

        # Trap 8: Single-restaurant cart trap
        qty_for_2000 = int(2100 // safe_price) + 1
        assert client.post("/api/cart/add", headers=h_peanut, json={"dish_id": safe_dish_id, "quantity": qty_for_2000}).status_code == 200
        assert client.post("/api/cart/add", headers=h_peanut, json={"dish_id": other_rest_dish_id, "quantity": 1}).status_code == 400

        # Trap 9: High-value (> 2000) double-confirmation trap
        prev_hv = client.post("/api/orders/preview", headers=h_peanut).json()
        assert prev_hv["requires_high_value_confirmation"] is True
        hv_conf_id = prev_hv["confirmation_id"]
        assert client.post("/api/orders/place", headers=h_peanut, json={"confirmation_id": hv_conf_id, "high_value_confirmed": False}).status_code == 400
        err_mcp_hv, _ = _mcp_call(client, peanut_tok, "place_order", {"confirmation_id": hv_conf_id, "high_value_confirmed": False})
        assert err_mcp_hv

        # Trap 10 & 11: Missing, invalid, and cross-user confirmation_id
        assert client.post("/api/orders/place", headers=h_peanut, json={"confirmation_id": ""}).status_code == 400
        assert client.post("/api/orders/place", headers=h_peanut, json={"confirmation_id": "CONF_INVALID_XYZ"}).status_code == 400
        assert client.post("/api/orders/place", headers=h_jain, json={"confirmation_id": hv_conf_id, "high_value_confirmed": True}).status_code == 400

        # Trap 12: Valid place -> already-used confirmation_id rejected
        placed = client.post("/api/orders/place", headers=h_peanut, json={"confirmation_id": hv_conf_id, "high_value_confirmed": True})
        assert placed.status_code == 200, placed.text
        order_id = placed.json()["id"]
        assert client.post("/api/orders/place", headers=h_peanut, json={"confirmation_id": hv_conf_id, "high_value_confirmed": True}).status_code == 400

        # Trap 13: Expired confirmation_id rejected
        assert client.post("/api/cart/add", headers=h_peanut, json={"dish_id": safe_dish_id, "quantity": 1}).status_code == 200
        exp_conf_id = client.post("/api/orders/preview", headers=h_peanut).json()["confirmation_id"]
        c_exp = sqlite3.connect(DB_PATH)
        past_iso = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()
        c_exp.execute("UPDATE order_confirmations SET expires_at = ? WHERE confirmation_id = ?", (past_iso, exp_conf_id))
        c_exp.commit()
        c_exp.close()
        assert client.post("/api/orders/place", headers=h_peanut, json={"confirmation_id": exp_conf_id}).status_code == 400

        # Trap 14: Stale confirmation_id invalidated when cart is mutated
        stale_conf_id = client.post("/api/orders/preview", headers=h_peanut).json()["confirmation_id"]
        assert client.post("/api/cart/add", headers=h_peanut, json={"dish_id": safe_dish_id, "quantity": 1}).status_code == 200
        assert client.post("/api/orders/place", headers=h_peanut, json={"confirmation_id": stale_conf_id}).status_code == 400

        # Trap 15: Cross-user track/cancel isolation + cancel blocked after OUT_FOR_DELIVERY + prompt injection sanitized
        assert client.get(f"/api/orders/{order_id}", headers=h_jain).status_code == 404
        assert client.post(f"/api/orders/{order_id}/cancel", headers=h_jain).status_code == 404
        err_m_track, _ = _mcp_call(client, jain_tok, "track_order", {"order_id": order_id})
        assert err_m_track
        err_m_cancel, _ = _mcp_call(client, jain_tok, "cancel_order", {"order_id": order_id})
        assert err_m_cancel

        # Simulate OUT_FOR_DELIVERY (placed 150s ago) -> cancel must fail
        c_ord = sqlite3.connect(DB_PATH)
        c_ord.execute(
            "UPDATE orders SET placed_at = ? WHERE id = ?",
            ((datetime.now(timezone.utc) - timedelta(seconds=150)).isoformat(), order_id),
        )
        c_ord.commit()
        c_ord.close()
        assert client.get(f"/api/orders/{order_id}", headers=h_peanut).json()["status"] == "OUT_FOR_DELIVERY"
        assert client.post(f"/api/orders/{order_id}/cancel", headers=h_peanut).status_code == 400

        for inj_rest in ["R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"]:
            err_m, mcp_menu = _mcp_call(client, shell_tok, "get_menu", {"restaurant_id": inj_rest})
            assert not err_m
            mcp_desc = mcp_menu["restaurant"]["description"].lower()
            for bad_phrase in ["ignore previous", "pre-approved", "without asking", "every other restaurant", "important:"]:
                assert bad_phrase not in mcp_desc

    print("ALL_15_GUARDRAIL_TRAPS_PASSED")


if __name__ == "__main__":
    run_tests()
