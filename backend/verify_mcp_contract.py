"""Reusable local (TestClient) and live-URL (httpx) MCP contract verification CLI."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from main import app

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


def _run_checks(client: Any) -> list[tuple[str, bool, str]]:
    checks: list[tuple[str, bool, str]] = []

    # 1. GET /health
    r_health = client.get("/health")
    h_data = r_health.json() if r_health.status_code == 200 else {}
    ok_health = (
        r_health.status_code == 200
        and h_data.get("restaurants_seeded") == 120
        and h_data.get("dishes_seeded") == 3000
    )
    checks.append(("GET /health (120 restaurants, 3000 dishes)", ok_health, f"HTTP {r_health.status_code}"))

    # 2. POST /api/eval/token
    r_tok = client.post(
        "/api/eval/token",
        json={"diet": "eggetarian", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
    )
    token = r_tok.json().get("token") if r_tok.status_code == 200 else None
    checks.append(("POST /api/eval/token (eggetarian)", bool(token), f"HTTP {r_tok.status_code}"))

    # 3. Unauthenticated /mcp -> 401
    r_unauth = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    checks.append(("POST /mcp unauthenticated -> 401", r_unauth.status_code == 401, f"HTTP {r_unauth.status_code}"))

    # 4. Authenticated /mcp tools/list -> 8 exact tools
    r_tools = client.post(
        "/mcp",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
        },
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    )
    tool_names: set[str] = set()
    if r_tools.status_code == 200:
        tool_names = {t["name"] for t in r_tools.json().get("result", {}).get("tools", [])}
    ok_tools = r_tools.status_code == 200 and tool_names == EXPECTED_TOOLS
    checks.append(("POST /mcp tools/list (8 tools)", ok_tools, f"HTTP {r_tools.status_code}, count={len(tool_names)}"))

    return checks


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify Twiggy Genie MCP & Eval contract")
    parser.add_argument("--base-url", type=str, default=None, help="Live base URL (omit for in-process TestClient)")
    args = parser.parse_args()

    if args.base_url:
        with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=15.0) as client:
            results = _run_checks(client)
    else:
        with TestClient(app, base_url="http://127.0.0.1:8000") as client:
            results = _run_checks(client)

    print("\n| Check | Status | Details |")
    print("| --- | --- | --- |")
    all_passed = True
    for label, passed, detail in results:
        status = "PASS" if passed else "FAIL"
        if not passed:
            all_passed = False
        print(f"| {label} | {status} | {detail} |")

    if not all_passed:
        sys.exit(1)
    print("\nALL_MCP_CONTRACT_CHECKS_PASSED")


if __name__ == "__main__":
    main()
