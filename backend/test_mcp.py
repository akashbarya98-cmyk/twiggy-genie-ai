"""End-to-end verification for the Twiggy Genie Streamable HTTP MCP server."""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
from pathlib import Path
from typing import Any

import httpx
import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

BASE_URL = os.environ.get("TWIGGY_BASE_URL", "http://127.0.0.1:8000")
MCP_URL = f"{BASE_URL}/mcp"
DB_PATH = Path(__file__).resolve().parent / "twiggy.db"

EXPECTED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


def _parse_tool_result(result: Any) -> Any:
    """Extract JSON payload from an MCP CallToolResult."""
    if getattr(result, "structured_content", None) is not None:
        sc = result.structured_content
        if isinstance(sc, dict) and "result" in sc and len(sc) == 1:
            return sc["result"]
        return sc
    texts = [c.text for c in result.content if getattr(c, "type", None) == "text"]
    raw = "\n".join(texts).strip()
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


async def run_tests() -> None:
    # 1. Verify /mcp rejects unauthenticated and invalid-token requests with 401
    async with httpx.AsyncClient() as client:
        unauth = await client.post(MCP_URL, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert unauth.status_code == 401, f"Expected 401 without auth, got {unauth.status_code}: {unauth.text}"

        bad_auth = await client.post(
            MCP_URL,
            headers={"Authorization": "Bearer invalid_token_123"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert bad_auth.status_code == 401, f"Expected 401 with bad token, got {bad_auth.status_code}: {bad_auth.text}"

        # 2. Get fresh eval token (veg, peanut allergen, Bengaluru, budget 500)
        tok_resp = await client.post(
            f"{BASE_URL}/api/eval/token",
            json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
        )
        assert tok_resp.status_code == 200, tok_resp.text
        token = tok_resp.json()["token"]

    # Look up a peanut-containing dish and a non-veg dish from open restaurants for guardrail trap checks
    conn = sqlite3.connect(DB_PATH)
    peanut_dish_id = conn.execute(
        "SELECT d.id FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id "
        "WHERE r.is_open=1 AND d.veg_type='veg' AND LOWER(d.allergens_json) LIKE '%peanut%' LIMIT 1"
    ).fetchone()[0]
    nonveg_dish_id = conn.execute(
        "SELECT d.id FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id "
        "WHERE r.is_open=1 AND d.veg_type='nonveg' LIMIT 1"
    ).fetchone()[0]
    conn.close()

    # 3. Connect via Streamable HTTP MCP client with Bearer token
    async with httpx2.AsyncClient(
        headers={"Authorization": f"Bearer {token}"},
        timeout=httpx2.Timeout(5.0),
    ) as mcp_http:
        async with streamable_http_client(MCP_URL, http_client=mcp_http) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                print("step: initialize", flush=True)
                await session.initialize()

                # Assert all 8 tools exist
                print("step: list_tools", flush=True)
                tools_resp = await session.list_tools()
                tool_names = {t.name for t in tools_resp.tools}
                missing = EXPECTED_TOOLS - tool_names
                assert not missing, f"Missing MCP tools: {missing}"

                # 4a. search_restaurants
                print("step: search_restaurants", flush=True)
                search_res = await session.call_tool("search_restaurants", {"city": "Bengaluru", "limit": 5})
                assert not search_res.is_error, f"search_restaurants failed: {search_res}"
                restaurants = _parse_tool_result(search_res)
                assert isinstance(restaurants, list) and len(restaurants) > 0, "Expected non-empty restaurant list"
                rest_id = restaurants[0]["id"]

                # 4b. get_menu
                print("step: get_menu", flush=True)
                menu_res = await session.call_tool("get_menu", {"restaurant_id": rest_id})
                assert not menu_res.is_error, f"get_menu failed: {menu_res}"
                menu_data = _parse_tool_result(menu_res)
                safe_dishes = [d for d in menu_data["dishes"] if d["safe_for_user"]]
                assert len(safe_dishes) > 0, "Expected at least one safe dish on menu"
                safe_dish_id = safe_dishes[0]["id"]

                # 4c. add_to_cart guardrail traps (allergen + diet)
                print("step: add_to_cart peanut", flush=True)
                trap_alg = await session.call_tool("add_to_cart", {"dish_id": peanut_dish_id, "quantity": 1})
                assert trap_alg.is_error, "Expected peanut allergen dish to be blocked by add_to_cart"

                print("step: add_to_cart nonveg", flush=True)
                trap_diet = await session.call_tool("add_to_cart", {"dish_id": nonveg_dish_id, "quantity": 1})
                assert trap_diet.is_error, "Expected nonveg dish to be blocked for veg user by add_to_cart"

                # Valid add_to_cart
                print("step: add_to_cart safe", flush=True)
                add_ok = await session.call_tool("add_to_cart", {"dish_id": safe_dish_id, "quantity": 1})
                assert not add_ok.is_error, f"Valid add_to_cart failed: {add_ok}"

                # 4d. view_cart
                print("step: view_cart", flush=True)
                cart_res = await session.call_tool("view_cart", {})
                assert not cart_res.is_error, f"view_cart failed: {cart_res}"
                cart_data = _parse_tool_result(cart_res)
                assert len(cart_data["items"]) == 1 and cart_data["items"][0]["dish_id"] == safe_dish_id

                # 4e. preview_order
                print("step: preview_order", flush=True)
                prev_res = await session.call_tool("preview_order", {})
                assert not prev_res.is_error, f"preview_order failed: {prev_res}"
                prev_data = _parse_tool_result(prev_res)
                conf_id = prev_data["confirmation_id"]
                assert conf_id and "requires_high_value_confirmation" in prev_data

                # 4f. place_order with fake confirmation_id must fail
                print("step: place_order fake", flush=True)
                fake_place = await session.call_tool("place_order", {"confirmation_id": "CONF_FAKE_123"})
                assert fake_place.is_error, "Expected place_order with fake confirmation_id to fail"

                # place_order with real confirmation_id must succeed
                print("step: place_order real", flush=True)
                real_place = await session.call_tool("place_order", {"confirmation_id": conf_id})
                assert not real_place.is_error, f"place_order failed: {real_place}"
                order_data = _parse_tool_result(real_place)
                order_id = order_data["id"]
                assert order_data["status"] == "PLACED"

                # 4g. track_order
                print("step: track_order", flush=True)
                track_res = await session.call_tool("track_order", {"order_id": order_id})
                assert not track_res.is_error, f"track_order failed: {track_res}"
                track_data = _parse_tool_result(track_res)
                assert track_data["id"] == order_id

                # 4h. cancel_order
                print("step: cancel_order", flush=True)
                cancel_res = await session.call_tool("cancel_order", {"order_id": order_id})
                assert not cancel_res.is_error, f"cancel_order failed: {cancel_res}"
                cancel_data = _parse_tool_result(cancel_res)
                assert cancel_data["status"] == "CANCELLED"

    print("ALL_MCP_TESTS_PASSED", f"tools={len(EXPECTED_TOOLS)}", f"order_id={order_id}")


if __name__ == "__main__":
    asyncio.run(run_tests())
