"""Pre-flight submission verification script for Twiggy Genie."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from main import app

EXPECTED_MCP_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}

SECRET_PATTERN = re.compile(r"(AIzaSy[0-9A-Za-z_-]{10,}|gsk_[0-9A-Za-z_-]{10,})")


def _scan_for_secrets() -> list[str]:
    hits: list[str] = []
    targets: list[Path] = []
    targets.extend((ROOT_DIR / "backend").glob("*.py"))
    targets.extend((ROOT_DIR / "evals").glob("*.py"))
    targets.extend([ROOT_DIR / "README.md", ROOT_DIR / "ARCHITECTURE.md"])
    for p in (ROOT_DIR / "frontend").rglob("*"):
        if p.is_file() and "node_modules" not in p.parts and "dist" not in p.parts:
            if p.suffix in {".ts", ".tsx", ".js", ".jsx", ".json", ".html", ".css"}:
                targets.append(p)

    for path in targets:
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if SECRET_PATTERN.search(text):
            hits.append(str(path.relative_to(ROOT_DIR)))
    return hits


def main() -> None:
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        # 1. GET /health returns 200 (120 restaurants, 3000 dishes)
        h_resp = client.get("/health")
        assert h_resp.status_code == 200, h_resp.text
        h_data = h_resp.json()
        assert h_data["restaurants_seeded"] == 120 and h_data["dishes_seeded"] == 3000, h_data

        # 2. POST /api/eval/token handles 'non-veg', 'eggetarian', 'jain', 'veg' cleanly
        expected_map = {
            "non-veg": "nonveg",
            "eggetarian": "eggetarian",
            "jain": "jain",
            "veg": "veg",
        }
        token = ""
        for raw_diet, norm_diet in expected_map.items():
            tok_resp = client.post(
                "/api/eval/token",
                json={"diet": raw_diet, "allergens": ["peanut"], "city": "Bangalore", "budget": 500},
            )
            assert tok_resp.status_code == 200, f"/api/eval/token failed for {raw_diet}: {tok_resp.text}"
            token = tok_resp.json()["token"]
            me_resp = client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
            assert me_resp.status_code == 200
            assert me_resp.json()["diet"] == norm_diet
            assert me_resp.json()["city"] == "Bengaluru"

        # 3. /mcp returns 401 without token and exposes exact 8 tools with token
        unauth = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert unauth.status_code == 401, f"Expected 401 on unauth /mcp, got {unauth.status_code}"

        tools_resp = client.post(
            "/mcp",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert tools_resp.status_code == 200, f"/mcp tools/list failed: {tools_resp.text}"
        tool_names = {t["name"] for t in tools_resp.json()["result"]["tools"]}
        assert tool_names == EXPECTED_MCP_TOOLS, f"Tool mismatch: {tool_names} vs {EXPECTED_MCP_TOOLS}"

        # 4. All 3 seeded logins succeed and PUT /api/profile updates profile properly
        for email in ("veg@twiggy.demo", "jain@twiggy.demo", "nonveg@twiggy.demo"):
            login_resp = client.post("/api/auth/login", json={"email": email, "password": "demo1234"})
            assert login_resp.status_code == 200, f"Demo login failed for {email}: {login_resp.text}"
            assert login_resp.json().get("token"), f"No token returned for {email}"

        upd_resp = client.put(
            "/api/profile",
            headers={"Authorization": f"Bearer {token}"},
            json={"name": "Eval Updated", "address": "MG Road", "city": "Mumbai", "diet": "jain", "budget": 650},
        )
        assert upd_resp.status_code == 200, upd_resp.text
        assert upd_resp.json()["city"] == "Mumbai" and upd_resp.json()["diet"] == "jain"

    # 5. evals/results.json exists with 40 evaluated intents and 0 constraint violations
    results_path = ROOT_DIR / "evals" / "results.json"
    assert results_path.exists(), "evals/results.json does not exist"
    eval_data = json.loads(results_path.read_text(encoding="utf-8"))
    eval_count = len(eval_data.get("results", []))
    violations = int(eval_data.get("summary", {}).get("total_constraint_violations", -1))
    assert eval_count == 40, f"Expected 40 evaluated intents, got {eval_count}"
    assert violations == 0, f"Expected 0 constraint violations, got {violations}"

    # 6. No real API keys leaked in source/docs
    secret_hits = _scan_for_secrets()
    assert not secret_hits, f"Real API keys found in: {secret_hits}"

    print(
        "PREFLIGHT_VERIFICATION_PASSED",
        f"mcp_tools={len(tool_names)}",
        "demo_logins=3/3",
        f"eval_intents={eval_count}",
        f"violations={violations}",
        "secrets_leaked=0",
    )


if __name__ == "__main__":
    main()
