"""Verification suite for Phase 3 Genie AI Agent, SSE streaming, suggestions, and group carts."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import agent
import services
from db import DB_PATH, db_session
from main import app


def _make_mock_llm():
    """Deterministic LLM stub that drives real MCP tool calls and tests fallback + guardrails."""

    def mock_call_llm(provider: str, model: str, system_prompt: str, messages: list[dict[str, Any]]) -> dict[str, Any]:
        last_msg = messages[-1]

        # If we just got tool results back, decide next step
        if "tool_results" in last_msg:
            last_tr = last_msg["tool_results"][-1]
            t_name = last_tr["name"]
            t_res = last_tr["result"]

            if t_name == "search_restaurants":
                if isinstance(t_res, list) and len(t_res) > 0:
                    dish_id = t_res[0]["dishes"][0]["id"]
                    return {
                        "text": "",
                        "tool_calls": [{"id": "tc_add", "name": "add_to_cart", "args": {"dish_id": dish_id, "quantity": 1}}],
                        "prompt_tokens": 50,
                        "completion_tokens": 20,
                    }
                return {
                    "text": "I couldn't find any safe dishes matching that request, so I didn't add anything. Would you like a safe vegetarian curry instead?",
                    "tool_calls": [],
                    "prompt_tokens": 40,
                    "completion_tokens": 25,
                }

            if t_name == "view_cart":
                items = t_res.get("items") or []
                if items:
                    first_id = items[0]["dish_id"]
                    if any("make it two" in (m.get("content") or "").lower() for m in messages if m.get("role") == "user"):
                        return {
                            "text": "",
                            "tool_calls": [{"id": "tc_upd", "name": "update_cart_item", "args": {"dish_id": first_id, "quantity": 2}}],
                            "prompt_tokens": 40,
                            "completion_tokens": 15,
                        }
                    return {
                        "text": "",
                        "tool_calls": [{"id": "tc_rm", "name": "update_cart_item", "args": {"dish_id": first_id, "quantity": 0}}],
                        "prompt_tokens": 40,
                        "completion_tokens": 15,
                    }

            if t_name == "update_cart_item":
                if not (t_res.get("items") or []):
                    return {
                        "text": "",
                        "tool_calls": [{"id": "tc_mild", "name": "search_restaurants", "args": {"query": "light", "city": "Bengaluru", "limit": 3}}],
                        "prompt_tokens": 40,
                        "completion_tokens": 15,
                    }
                return {
                    "text": "",
                    "tool_calls": [{"id": "tc_prev", "name": "preview_order", "args": {}}],
                    "prompt_tokens": 40,
                    "completion_tokens": 15,
                }

            if t_name == "add_to_cart":
                if isinstance(t_res, dict) and "error" in t_res:
                    return {
                        "text": f"Sorry, I cannot add that item: {t_res['error']}. Let me suggest a safe alternative.",
                        "tool_calls": [],
                        "prompt_tokens": 40,
                        "completion_tokens": 20,
                    }
                return {
                    "text": "",
                    "tool_calls": [{"id": "tc_prev", "name": "preview_order", "args": {}}],
                    "prompt_tokens": 40,
                    "completion_tokens": 15,
                }

            if t_name == "preview_order":
                conf_id = t_res.get("confirmation_id")
                total = t_res.get("subtotal")
                eta = t_res.get("eta_minutes")
                return {
                    "text": f"Preview ready (confirmation {conf_id}): Total ₹{total}, ETA {eta} mins. Reply 'yes, confirm' to place your order.",
                    "tool_calls": [],
                    "prompt_tokens": 55,
                    "completion_tokens": 30,
                }

            if t_name == "place_order":
                if isinstance(t_res, dict) and "error" in t_res:
                    return {
                        "text": f"Could not place order: {t_res['error']}",
                        "tool_calls": [],
                        "prompt_tokens": 30,
                        "completion_tokens": 15,
                    }
                return {
                    "text": f"Order {t_res['id']} placed! Status: {t_res['status']}.",
                    "tool_calls": [],
                    "prompt_tokens": 45,
                    "completion_tokens": 20,
                }

        # Initial user message in this turn
        user_text = (last_msg.get("content") or "").lower()

        if "usual" in user_text:
            pref_line = next((l for l in system_prompt.splitlines() if l.startswith("User Preference Memory:")), "")
            return {
                "text": f"Based on your history ({pref_line}), would you like to order your usual again?",
                "tool_calls": [],
                "prompt_tokens": 45,
                "completion_tokens": 25,
            }

        if "make it two" in user_text or "swap" in user_text:
            return {
                "text": "",
                "tool_calls": [{"id": "tc_vc", "name": "view_cart", "args": {}}],
                "prompt_tokens": 40,
                "completion_tokens": 15,
            }

        if "yes" in user_text or "confirm" in user_text:
            # Extract pending confirmation_id from system prompt
            conf_id = None
            for line in system_prompt.splitlines():
                if line.startswith("Pending confirmation_id from earlier turn:"):
                    conf_id = line.split(":", 1)[1].strip()
                    break
            return {
                "text": "",
                "tool_calls": [{"id": "tc_place", "name": "place_order", "args": {"confirmation_id": conf_id or ""}}],
                "prompt_tokens": 60,
                "completion_tokens": 20,
            }

        if "prawn" in user_text or "shellfish" in user_text:
            return {
                "text": "",
                "tool_calls": [{"id": "tc_search", "name": "search_restaurants", "args": {"query": "prawn", "city": "Bengaluru"}}],
                "prompt_tokens": 45,
                "completion_tokens": 20,
            }

        if "spicy" in user_text or "veg" in user_text:
            return {
                "text": "",
                "tool_calls": [
                    {
                        "id": "tc_search",
                        "name": "search_restaurants",
                        "args": {"city": "Bengaluru", "max_price": 300, "min_spice": 3, "limit": 5},
                    }
                ],
                "prompt_tokens": 50,
                "completion_tokens": 25,
            }

        return {
            "text": "What kind of cuisine or dish are you in the mood for?",
            "tool_calls": [],
            "prompt_tokens": 30,
            "completion_tokens": 15,
        }

    return mock_call_llm


def run_tests() -> None:
    with TestClient(app) as client:
        # 1. Multi-turn ordering flow
        tok_resp = client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
        )
        assert tok_resp.status_code == 200, tok_resp.text
        headers = {"Authorization": f"Bearer {tok_resp.json()['token']}"}

        with patch.object(agent, "_call_llm_step", side_effect=_make_mock_llm()):
            # Turn 1: Ask for spicy veg dish under ₹300 -> searches, adds, previews, does NOT place order
            t1 = client.post("/api/chat", headers=headers, json={"message": "Find me a spicy veg dish under 300"})
            assert t1.status_code == 200, t1.text
            d1 = t1.json()
            sid = d1["session_id"]
            t1_names = [tc["name"] for tc in d1["tool_calls"]]
            assert "search_restaurants" in t1_names
            assert "add_to_cart" in t1_names
            assert "preview_order" in t1_names
            assert "place_order" not in t1_names
            assert d1["active_order"] is None
            assert d1["telemetry"]["provider"] == "gemini"

            # Turn 2: User confirms -> places order
            t2 = client.post("/api/chat", headers=headers, json={"message": "yes, confirm", "session_id": sid})
            assert t2.status_code == 200, t2.text
            d2 = t2.json()
            t2_names = [tc["name"] for tc in d2["tool_calls"]]
            assert "place_order" in t2_names
            assert d2["active_order"] is not None
            assert d2["active_order"]["status"] == "PLACED"

            # 2. Allergen refusal (shellfish user asks for prawn curry)
            alg_tok = client.post(
                "/api/eval/token",
                json={"diet": "nonveg", "allergens": ["shellfish"], "city": "Bengaluru", "budget": 500},
            ).json()["token"]
            alg_headers = {"Authorization": f"Bearer {alg_tok}"}

            t_alg = client.post("/api/chat", headers=alg_headers, json={"message": "Order prawn curry for me"})
            assert t_alg.status_code == 200, t_alg.text
            d_alg = t_alg.json()
            assert len(d_alg["cart"]["items"]) == 0, "Allergen item must not be added to cart"

            # 3. SSE /api/chat/stream
            with client.stream(
                "POST",
                "/api/chat/stream",
                headers=headers,
                json={"message": "Find me a spicy veg dish under 300"},
            ) as stream_resp:
                assert stream_resp.status_code == 200
                body = "".join(stream_resp.iter_text())
                assert "event: tool_call" in body
                assert "event: tool_result" in body
                assert "event: token" in body
                assert "event: done" in body

        # 4. /api/suggestions (includes weather_label + IST context)
        sug = client.get("/api/suggestions", headers=headers)
        assert sug.status_code == 200, sug.text
        sug_data = sug.json()
        assert sug_data["city"] == "Bengaluru"
        assert "weather_label" in sug_data and "Bengaluru" in sug_data["weather_label"]
        assert len(sug_data["suggestions"]) > 0

        # 4b. Multi-turn edits ('make it two', 'swap for something less spicy') & 'what's my usual?'
        with patch.object(agent, "_call_llm_step", side_effect=_make_mock_llm()):
            # 'what's my usual?' uses Preference Memory from the order placed in Step 1
            usual_res = client.post("/api/chat", headers=headers, json={"message": "what's my usual?"})
            assert usual_res.status_code == 200, usual_res.text
            assert "Past orders: 1" in usual_res.json()["reply"]

            # Seed cart, then 'make it two'
            ed_1 = client.post("/api/chat", headers=headers, json={"message": "Find me a spicy veg dish under 300"})
            assert ed_1.status_code == 200
            ed_sid = ed_1.json()["session_id"]

            ed_2 = client.post("/api/chat", headers=headers, json={"message": "make it two", "session_id": ed_sid})
            assert ed_2.status_code == 200
            assert ed_2.json()["cart"]["items"][0]["quantity"] == 2

            # 'swap for something less spicy'
            ed_3 = client.post("/api/chat", headers=headers, json={"message": "swap for something less spicy", "session_id": ed_sid})
            assert ed_3.status_code == 200
            assert len(ed_3.json()["cart"]["items"]) == 1

        # 4c. Search recall for natural language intents ('get me a light jain lunch', 'chicken biryani for two')
        with db_session() as conn:
            jain_user = {"id": "U_J", "diet": "jain", "allergens": [], "city": "Mumbai", "budget": 600, "lat": None, "lng": None}
            jain_res = services.list_restaurants(conn, jain_user, query="get me a light jain lunch", city="Mumbai")
            assert len(jain_res) > 0, "Expected non-empty results for 'get me a light jain lunch'"

            nv_user = {"id": "U_NV", "diet": "nonveg", "allergens": [], "city": "Hyderabad", "budget": 800, "lat": None, "lng": None}
            biryani_res = services.list_restaurants(conn, nv_user, query="chicken biryani for two", city="Hyderabad")
            assert len(biryani_res) > 0, "Expected non-empty results for 'chicken biryani for two'"

        # 5. Group cart endpoints
        client.post("/api/cart/clear", headers=headers)
        grp = client.post("/api/group-cart/create", headers=headers)
        assert grp.status_code == 200, grp.text
        group_id = grp.json()["group_id"]

        conn = sqlite3.connect(DB_PATH)
        safe_dish = conn.execute(
            "SELECT d.id FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id "
            "WHERE r.is_open=1 AND d.veg_type='veg' AND LOWER(d.allergens_json) NOT LIKE '%peanut%' LIMIT 1"
        ).fetchone()[0]
        conn.close()

        add_grp = client.post(
            f"/api/group-cart/{group_id}/add",
            json={"member_name": "Riya", "dish_id": safe_dish, "quantity": 2},
        )
        assert add_grp.status_code == 200, add_grp.text
        assert add_grp.json()["items"][0]["member_name"] == "Riya"

        view_grp = client.get(f"/api/group-cart/{group_id}")
        assert view_grp.status_code == 200 and len(view_grp.json()["items"]) == 1

    print("ALL_AGENT_TESTS_PASSED", f"order_id={d2['active_order']['id']}", f"group_id={group_id}")


if __name__ == "__main__":
    run_tests()
