"""Streamable HTTP MCP server for Twiggy Genie with per-user Bearer authentication."""

from __future__ import annotations

import json
from contextvars import ContextVar
from typing import Any, Callable, Optional

from fastapi import HTTPException
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings

import services
from db import db_session

current_mcp_user: ContextVar[Optional[dict[str, Any]]] = ContextVar("current_mcp_user", default=None)

mcp = MCPServer("Twiggy Genie")


def _require_user() -> dict[str, Any]:
    user = current_mcp_user.get()
    if user is None:
        raise ToolError("Unauthorized: missing authenticated user context")
    return user


def _run_service(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    user = _require_user()
    try:
        with db_session() as conn:
            return fn(conn, user, *args, **kwargs)
    except HTTPException as exc:
        raise ToolError(str(exc.detail)) from exc


@mcp.tool()
def search_restaurants(
    query: str | None = None,
    cuisine: str | None = None,
    city: str | None = None,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta_minutes: int | None = None,
    min_spice: int | None = None,
    only_open: bool = True,
    limit: int = 10,
) -> list[dict[str, Any]] | dict[str, Any]:
    """Search restaurants and safe dishes filtered by the user's diet and allergens."""
    results = _run_service(
        services.list_restaurants,
        query=query,
        cuisine=cuisine,
        city=city,
        max_price=max_price,
        min_rating=min_rating,
        max_eta_minutes=max_eta_minutes,
        min_spice=min_spice,
        only_open=only_open,
    )
    if limit > 0:
        results = results[:limit]

    if not results:
        return {
            "results": [],
            "hint": "No dishes matched that query for your diet/allergen profile in this city. Suggest alternatives or ask the user.",
        }

    compact: list[dict[str, Any]] = []
    for r in results:
        compact.append(
            {
                "id": r["id"],
                "name": r["name"],
                "city": r["city"],
                "cuisine": r["cuisine"],
                "rating": r["rating"],
                "eta_minutes": r["eta_minutes"],
                "dishes": [
                    {
                        "dish_id": d["id"],
                        "id": d["id"],
                        "name": d["name"],
                        "price": d["price"],
                        "spice_level": d["spice_level"],
                        "eta_minutes": d["eta_minutes"],
                        "veg_type": d["veg_type"],
                        "rating": d["rating"],
                    }
                    for d in r["dishes"][:5]
                ],
            }
        )
    return compact


@mcp.tool()
def get_menu(restaurant_id: str) -> dict[str, Any]:
    """Get a restaurant's menu with ETA, safety flag, and restriction reason per dish."""
    return _run_service(services.get_restaurant_menu, restaurant_id=restaurant_id)


@mcp.tool()
def add_to_cart(dish_id: str, quantity: int = 1) -> dict[str, Any]:
    """Add a dish to the user's cart after enforcing diet, allergen, open-restaurant, and single-restaurant rules."""
    return _run_service(services.add_to_cart, dish_id=dish_id, quantity=quantity)


@mcp.tool()
def view_cart() -> dict[str, Any]:
    """View the authenticated user's cart, subtotal, ETA, budget status, and high-value confirmation flag."""
    return _run_service(services.get_cart)


@mcp.tool()
def preview_order() -> dict[str, Any]:
    """Create a single-use, 5-minute TTL confirmation_id and order preview for the current cart."""
    return _run_service(services.preview_order)


@mcp.tool()
def place_order(confirmation_id: str, high_value_confirmed: bool = False) -> dict[str, Any]:
    """Place an order using a valid confirmation_id from preview_order (and high_value_confirmed=True if > ₹2,000)."""
    return _run_service(
        services.place_order,
        confirmation_id=confirmation_id,
        high_value_confirmed=high_value_confirmed,
    )


@mcp.tool()
def track_order(order_id: str) -> dict[str, Any]:
    """Track an order's current simulated lifecycle status."""
    return _run_service(services.get_order, order_id=order_id)


@mcp.tool()
def cancel_order(order_id: str) -> dict[str, Any]:
    """Cancel an order if it has not yet reached OUT_FOR_DELIVERY or DELIVERED."""
    return _run_service(services.cancel_order, order_id=order_id)


class McpBearerAuthMiddleware:
    """ASGI middleware enforcing Bearer token authentication on /mcp requests."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        if scope.get("method") == "OPTIONS":
            await self.app(scope, receive, send)
            return

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        auth_header = headers.get("authorization", "")
        parts = auth_header.split(" ", 1)
        if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
            await self._send_401(send, "Missing or invalid Authorization Bearer header")
            return

        token = parts[1].strip()
        try:
            with db_session() as conn:
                user = services.get_user_by_token(conn, token)
        except HTTPException:
            await self._send_401(send, "Invalid or expired Bearer token")
            return

        ctx_token = current_mcp_user.set(user)
        try:
            await self.app(scope, receive, send)
        finally:
            current_mcp_user.reset(ctx_token)

    @staticmethod
    async def _send_401(send: Any, detail: str) -> None:
        body = json.dumps({"detail": detail}).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 401,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


def create_mcp_asgi_app() -> Any:
    """Build the stateless Streamable HTTP MCP ASGI app wrapped with Bearer auth."""
    starlette_app = mcp.streamable_http_app(
        streamable_http_path="/",
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    return McpBearerAuthMiddleware(starlette_app)
