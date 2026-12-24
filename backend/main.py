"""FastAPI application and HTTP endpoints for Twiggy Genie Phase 1."""

from __future__ import annotations

import asyncio
import json
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import agent
import services
from db import db_session, init_db
from mcp_server import create_mcp_asgi_app, mcp

security = HTTPBearer(auto_error=True)

DietType = Literal["veg", "jain", "eggetarian", "nonveg"]

mcp_asgi_app = create_mcp_asgi_app()


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    with db_session() as conn:
        services.seed_demo_users(conn)
    async with mcp.session_manager.run():
        yield


app = FastAPI(
    title="Twiggy Genie API",
    version="1.0.0",
    description="Phase 1 & 2 backend for Twiggy Genie food delivery platform.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["Authorization", "Mcp-Session-Id", "Content-Type", "*"],
    expose_headers=["Mcp-Session-Id", "Content-Type"],
)


class McpPathNormalizeMiddleware:
    """Pure ASGI middleware to rewrite /mcp -> /mcp/ without 307 redirects."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") == "http" and scope.get("path") == "/mcp":
            scope = dict(scope)
            scope["path"] = "/mcp/"
        await self.app(scope, receive, send)


app.add_middleware(McpPathNormalizeMiddleware)
app.mount("/mcp", mcp_asgi_app)


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
) -> dict[str, Any]:
    with db_session() as conn:
        return services.get_user_by_token(conn, credentials.credentials)


class SignupRequest(BaseModel):
    email: str
    password: str = Field(min_length=4)
    name: str
    diet: DietType = "nonveg"
    allergens: list[str] = Field(default_factory=list)
    city: str = "Bengaluru"
    budget: float = Field(default=500.0, gt=0)
    address: str = ""
    lat: Optional[float] = None
    lng: Optional[float] = None


class ProfileUpdateRequest(BaseModel):
    name: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = None
    diet: Optional[DietType] = None
    allergens: Optional[list[str]] = None
    budget: Optional[float] = Field(default=None, gt=0)


class LoginRequest(BaseModel):
    email: str
    password: str


class EvalTokenRequest(BaseModel):
    diet: DietType = "nonveg"
    allergens: list[str] = Field(default_factory=list)
    city: str = "Bengaluru"
    budget: float = Field(default=500.0, gt=0)
    address: str = ""
    lat: Optional[float] = None
    lng: Optional[float] = None


class ProfileUpdateRequest(BaseModel):
    name: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = None
    diet: Optional[DietType] = None
    allergens: Optional[list[str]] = None
    budget: Optional[float] = Field(default=None, gt=0)


class CartAddRequest(BaseModel):
    dish_id: str
    quantity: int = Field(default=1, ge=1)


class OrderPlaceRequest(BaseModel):
    confirmation_id: str = ""
    high_value_confirmed: bool = False
    delivery_address: Optional[str] = None


@app.get("/health")
def health() -> dict[str, Any]:
    with db_session() as conn:
        restaurants_seeded = int(conn.execute("SELECT COUNT(*) FROM restaurants").fetchone()[0])
        dishes_seeded = int(conn.execute("SELECT COUNT(*) FROM dishes").fetchone()[0])
    return {
        "status": "ok",
        "restaurants_seeded": restaurants_seeded,
        "dishes_seeded": dishes_seeded,
        "mcp_endpoint": "/mcp",
        "eval_token_endpoint": "/api/eval/token",
    }


@app.post("/api/auth/signup")
def auth_signup(payload: SignupRequest) -> dict[str, Any]:
    with db_session() as conn:
        return services.signup_user(
            conn=conn,
            email=payload.email,
            password=payload.password,
            name=payload.name,
            diet=payload.diet,
            allergens=payload.allergens,
            city=payload.city,
            budget=payload.budget,
            address=payload.address,
            lat=payload.lat,
            lng=payload.lng,
        )


@app.put("/api/profile")
def update_profile(
    payload: ProfileUpdateRequest,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    with db_session() as conn:
        return services.update_user_profile(
            conn=conn,
            user=user,
            name=payload.name,
            address=payload.address,
            city=payload.city,
            diet=payload.diet,
            allergens=payload.allergens,
            budget=payload.budget,
        )


@app.post("/api/auth/login")
def auth_login(payload: LoginRequest) -> dict[str, Any]:
    with db_session() as conn:
        return services.login_user(conn=conn, email=payload.email, password=payload.password)


@app.get("/api/me")
def get_me(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return user


@app.post("/api/eval/token")
def eval_token(payload: EvalTokenRequest) -> dict[str, str]:
    with db_session() as conn:
        return services.create_eval_token(
            conn=conn,
            diet=payload.diet,
            allergens=payload.allergens,
            city=payload.city,
            budget=payload.budget,
            lat=payload.lat,
            lng=payload.lng,
        )


@app.put("/api/profile")
def update_profile(
    payload: ProfileUpdateRequest,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    with db_session() as conn:
        return services.update_user_profile(
            conn=conn,
            user=user,
            name=payload.name,
            address=payload.address,
            city=payload.city,
            diet=payload.diet,
            allergens=payload.allergens,
            budget=payload.budget,
        )


@app.get("/api/restaurants")
def get_restaurants(
    query: Optional[str] = Query(default=None),
    cuisine: Optional[str] = Query(default=None),
    city: Optional[str] = Query(default=None),
    max_price: Optional[float] = Query(default=None),
    min_rating: Optional[float] = Query(default=None),
    max_eta_minutes: Optional[int] = Query(default=None),
    min_spice: Optional[int] = Query(default=None),
    only_open: bool = Query(default=True),
    user: dict[str, Any] = Depends(get_current_user),
) -> list[dict[str, Any]]:
    with db_session() as conn:
        return services.list_restaurants(
            conn=conn,
            user=user,
            query=query,
            cuisine=cuisine,
            city=city,
            max_price=max_price,
            min_rating=min_rating,
            max_eta_minutes=max_eta_minutes,
            min_spice=min_spice,
            only_open=only_open,
        )


@app.get("/api/restaurants/{restaurant_id}/menu")
def get_restaurant_menu(
    restaurant_id: str,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    with db_session() as conn:
        return services.get_restaurant_menu(conn=conn, user=user, restaurant_id=restaurant_id)


@app.post("/api/cart/add")
def cart_add(
    payload: CartAddRequest,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    with db_session() as conn:
        return services.add_to_cart(
            conn=conn,
            user=user,
            dish_id=payload.dish_id,
            quantity=payload.quantity,
        )


@app.get("/api/cart")
def cart_get(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    with db_session() as conn:
        return services.get_cart(conn=conn, user=user)


@app.post("/api/cart/clear")
def cart_clear(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    with db_session() as conn:
        return services.clear_cart(conn=conn, user=user)


class CartUpdateRequest(BaseModel):
    dish_id: str
    quantity: int = Field(ge=0)


@app.post("/api/cart/update")
def cart_update(
    payload: CartUpdateRequest,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    with db_session() as conn:
        return services.update_cart_item(conn=conn, user=user, dish_id=payload.dish_id, quantity=payload.quantity)


@app.post("/api/orders/preview")
def orders_preview(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    with db_session() as conn:
        return services.preview_order(conn=conn, user=user)


@app.post("/api/orders/place")
def orders_place(
    payload: OrderPlaceRequest,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    with db_session() as conn:
        return services.place_order(
            conn=conn,
            user=user,
            confirmation_id=payload.confirmation_id,
            high_value_confirmed=payload.high_value_confirmed,
            delivery_address=payload.delivery_address,
        )


@app.get("/api/orders")
def orders_list(user: dict[str, Any] = Depends(get_current_user)) -> list[dict[str, Any]]:
    with db_session() as conn:
        return services.list_orders(conn=conn, user=user)


@app.get("/api/orders/{order_id}")
def orders_get(
    order_id: str,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    with db_session() as conn:
        return services.get_order(conn=conn, user=user, order_id=order_id)


@app.post("/api/orders/{order_id}/cancel")
def orders_cancel(
    order_id: str,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    with db_session() as conn:
        return services.cancel_order(conn=conn, user=user, order_id=order_id)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    session_id: Optional[str] = None


class GroupCartAddRequest(BaseModel):
    member_name: str = Field(default="Friend", min_length=1)
    dish_id: str
    quantity: int = Field(default=1, ge=1)


def _format_sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@app.post("/api/chat")
async def chat_endpoint(
    payload: ChatRequest,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        return await agent.run_agent(user=user, message=payload.message, session_id=payload.session_id)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/chat/stream")
async def chat_stream_endpoint(
    payload: ChatRequest,
    user: dict[str, Any] = Depends(get_current_user),
) -> StreamingResponse:
    async def event_generator():
        async for evt in agent.run_agent_stream(user=user, message=payload.message, session_id=payload.session_id):
            yield _format_sse(evt["event"], evt["data"])

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/orders/{order_id}/stream")
async def orders_stream(
    order_id: str,
    user: dict[str, Any] = Depends(get_current_user),
) -> StreamingResponse:
    with db_session() as conn:
        initial = services.get_order(conn, user, order_id)

    async def status_generator():
        last_status = None
        current = initial
        while True:
            if current["status"] != last_status:
                last_status = current["status"]
                yield _format_sse("status", current)
            if current["status"] in {"DELIVERED", "CANCELLED"}:
                yield _format_sse("done", current)
                break
            await asyncio.sleep(2.0)
            with db_session() as conn:
                current = services.get_order(conn, user, order_id)

    return StreamingResponse(
        status_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/suggestions")
def suggestions_endpoint(
    limit: int = Query(default=6, ge=1, le=20),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    with db_session() as conn:
        return services.get_suggestions(conn=conn, user=user, limit=limit)


@app.post("/api/group-cart/create")
def group_cart_create(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    with db_session() as conn:
        return services.create_group_cart(conn=conn, user=user)


@app.get("/api/group-cart/{group_id}")
def group_cart_get(group_id: str) -> dict[str, Any]:
    with db_session() as conn:
        return services.get_group_cart(conn=conn, group_id=group_id)


@app.post("/api/group-cart/{group_id}/add")
def group_cart_add(group_id: str, payload: GroupCartAddRequest) -> dict[str, Any]:
    with db_session() as conn:
        return services.add_to_group_cart(
            conn=conn,
            group_id=group_id,
            member_name=payload.member_name,
            dish_id=payload.dish_id,
            quantity=payload.quantity,
        )
