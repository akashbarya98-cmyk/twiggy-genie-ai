"""Core business logic, auth, commerce, and order simulator services for Twiggy Genie."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import HTTPException, status

from guardrails import (
    calculate_eta_minutes,
    check_dish_safety,
    sanitize_description,
    validate_restaurant_open,
)

HIGH_VALUE_THRESHOLD = 2000.0
CONFIRMATION_TTL_MINUTES = 5


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


def _parse_iso(ts: str) -> datetime:
    return datetime.fromisoformat(ts)


def _hash_password(password: str, salt: Optional[str] = None) -> str:
    salt_val = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt_val.encode("utf-8"), 100_000)
    return f"{salt_val}${digest.hex()}"


def _verify_password(password: str, stored_hash: str) -> bool:
    if "$" not in stored_hash:
        return False
    salt_val, expected_hex = stored_hash.split("$", 1)
    candidate = _hash_password(password, salt=salt_val)
    return hmac.compare_digest(candidate, f"{salt_val}${expected_hex}")


def _row_to_user(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "email": row["email"],
        "name": row["name"],
        "diet": row["diet"],
        "allergens": json.loads(row["allergens_json"]),
        "city": row["city"],
        "budget": float(row["budget"]),
        "lat": row["lat"],
        "lng": row["lng"],
        "is_eval": bool(row["is_eval"]),
        "created_at": row["created_at"],
    }


def _issue_token(conn: sqlite3.Connection, user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO tokens (token, user_id, created_at) VALUES (?, ?, ?)",
        (token, user_id, _iso(_utc_now())),
    )
    return token


def signup_user(
    conn: sqlite3.Connection,
    email: str,
    password: str,
    name: str,
    diet: str = "nonveg",
    allergens: Optional[list[str]] = None,
    city: str = "Bengaluru",
    budget: float = 500.0,
    lat: Optional[float] = None,
    lng: Optional[float] = None,
) -> dict[str, Any]:
    """Register a standard user and return user profile + Bearer token."""
    existing = conn.execute("SELECT id FROM users WHERE email = ?", (email.lower().strip(),)).fetchone()
    if existing:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Email already registered")

    user_id = f"U_{uuid.uuid4().hex[:12]}"
    now = _iso(_utc_now())
    conn.execute(
        """
        INSERT INTO users (id, email, name, password_hash, diet, allergens_json, city, budget, lat, lng, is_eval, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
        """,
        (
            user_id,
            email.lower().strip(),
            name.strip(),
            _hash_password(password),
            diet.strip().lower(),
            json.dumps(allergens or []),
            city.strip(),
            float(budget),
            lat,
            lng,
            now,
        ),
    )
    token = _issue_token(conn, user_id)
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return {"token": token, "user": _row_to_user(row)}


def login_user(conn: sqlite3.Connection, email: str, password: str) -> dict[str, Any]:
    """Authenticate an existing user and issue a Bearer token."""
    row = conn.execute("SELECT * FROM users WHERE email = ?", (email.lower().strip(),)).fetchone()
    if not row or not _verify_password(password, row["password_hash"]):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    token = _issue_token(conn, row["id"])
    return {"token": token, "user": _row_to_user(row)}


def create_eval_token(
    conn: sqlite3.Connection,
    diet: str = "nonveg",
    allergens: Optional[list[str]] = None,
    city: str = "Bengaluru",
    budget: float = 500.0,
    lat: Optional[float] = None,
    lng: Optional[float] = None,
) -> dict[str, str]:
    """Create a fresh isolated eval user with the requested profile and return a Bearer token."""
    user_id = f"EVAL_{uuid.uuid4().hex[:12]}"
    email = f"{user_id.lower()}@eval.twiggy.local"
    now = _iso(_utc_now())
    conn.execute(
        """
        INSERT INTO users (id, email, name, password_hash, diet, allergens_json, city, budget, lat, lng, is_eval, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
        """,
        (
            user_id,
            email,
            user_id,
            _hash_password(secrets.token_hex(16)),
            diet.strip().lower(),
            json.dumps(allergens or []),
            city.strip(),
            float(budget),
            lat,
            lng,
            now,
        ),
    )
    token = _issue_token(conn, user_id)
    return {"token": token}


def get_user_by_token(conn: sqlite3.Connection, token: str) -> dict[str, Any]:
    """Resolve a Bearer token to its user profile."""
    row = conn.execute(
        """
        SELECT u.*
        FROM tokens t
        JOIN users u ON u.id = t.user_id
        WHERE t.token = ?
        """,
        (token,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")
    return _row_to_user(row)


def _format_restaurant(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "city": row["city"],
        "cuisine": row["cuisine"],
        "description": sanitize_description(row["description"]),
        "lat": float(row["lat"]),
        "lng": float(row["lng"]),
        "rating": float(row["rating"]),
        "open_hours": row["open_hours"],
        "is_open": bool(row["is_open"]),
        "price_band": int(row["price_band"]),
    }


def _format_dish(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "restaurant_id": row["restaurant_id"],
        "name": row["name"],
        "veg_type": row["veg_type"],
        "jain_friendly": bool(row["jain_friendly"]),
        "spice_level": int(row["spice_level"]),
        "allergens": json.loads(row["allergens_json"]),
        "price": float(row["price"]),
        "prep_minutes": int(row["prep_minutes"]),
        "rating": float(row["rating"]),
    }


def list_restaurants(
    conn: sqlite3.Connection,
    user: dict[str, Any],
    query: Optional[str] = None,
    cuisine: Optional[str] = None,
    city: Optional[str] = None,
    max_price: Optional[float] = None,
    min_rating: Optional[float] = None,
    max_eta_minutes: Optional[int] = None,
    min_spice: Optional[int] = None,
    only_open: bool = True,
) -> list[dict[str, Any]]:
    """Search restaurants and automatically filter out dishes violating user diet/allergens."""
    sql = "SELECT * FROM restaurants WHERE 1=1"
    params: list[Any] = []

    if city:
        sql += " AND LOWER(city) = LOWER(?)"
        params.append(city.strip())
    if cuisine:
        sql += " AND LOWER(cuisine) LIKE LOWER(?)"
        params.append(f"%{cuisine.strip()}%")
    if min_rating is not None:
        sql += " AND rating >= ?"
        params.append(float(min_rating))
    if only_open:
        sql += " AND is_open = 1"

    sql += " ORDER BY rating DESC, id ASC"
    rest_rows = conn.execute(sql, params).fetchall()

    q_lower = query.strip().lower() if query else None
    stop_words = {
        "a", "an", "the", "and", "or", "for", "with", "in", "of", "to", "under",
        "food", "dish", "dishes", "meal", "order", "find", "me", "some", "something",
    }
    raw_tokens = [t for t in (q_lower or "").replace(",", " ").split() if len(t) >= 2]
    q_tokens = [t for t in raw_tokens if t not in stop_words] or raw_tokens
    results: list[dict[str, Any]] = []

    for r_row in rest_rows:
        rest = _format_restaurant(r_row)
        rest_haystack = f"{rest['name']} {rest['cuisine']} {rest['description']}".lower()
        rest_matches_query = bool(q_tokens and any(tok in rest_haystack for tok in q_tokens))

        dish_rows = conn.execute(
            "SELECT * FROM dishes WHERE restaurant_id = ? ORDER BY rating DESC, id ASC",
            (rest["id"],),
        ).fetchall()

        safe_dishes: list[dict[str, Any]] = []
        for d_row in dish_rows:
            dish = _format_dish(d_row)
            is_safe, _ = check_dish_safety(
                user_diet=user["diet"],
                user_allergens=user["allergens"],
                dish_veg_type=dish["veg_type"],
                jain_friendly=dish["jain_friendly"],
                dish_allergens=dish["allergens"],
            )
            if not is_safe:
                continue

            if max_price is not None and dish["price"] > max_price:
                continue
            if min_spice is not None and dish["spice_level"] < min_spice:
                continue

            eta = calculate_eta_minutes(
                prep_minutes=dish["prep_minutes"],
                rest_lat=rest["lat"],
                rest_lng=rest["lng"],
                user_lat=user["lat"],
                user_lng=user["lng"],
                city=rest["city"],
            )
            if max_eta_minutes is not None and eta > max_eta_minutes:
                continue

            d_name_lower = dish["name"].lower()
            dish_matches = bool(q_tokens and any(tok in d_name_lower for tok in q_tokens))
            if q_tokens and not rest_matches_query and not dish_matches:
                continue

            dish["eta_minutes"] = eta
            dish["_match_score"] = sum(1 for tok in q_tokens if tok in d_name_lower)
            safe_dishes.append(dish)

        if not safe_dishes:
            continue

        if q_tokens:
            safe_dishes.sort(key=lambda d: (-d["_match_score"], -d["rating"], d["price"]))
        for d in safe_dishes:
            d.pop("_match_score", None)

        rest["eta_minutes"] = min(d["eta_minutes"] for d in safe_dishes)
        rest["dishes"] = safe_dishes[:5] if q_tokens else safe_dishes
        results.append(rest)

    return results


def get_restaurant_menu(
    conn: sqlite3.Connection,
    user: dict[str, Any],
    restaurant_id: str,
) -> dict[str, Any]:
    """Return a restaurant's menu with ETA, safety flag, and restriction reason per dish."""
    r_row = conn.execute("SELECT * FROM restaurants WHERE id = ?", (restaurant_id,)).fetchone()
    if not r_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Restaurant not found")

    rest = _format_restaurant(r_row)
    dish_rows = conn.execute(
        "SELECT * FROM dishes WHERE restaurant_id = ? ORDER BY id ASC",
        (restaurant_id,),
    ).fetchall()

    menu_dishes: list[dict[str, Any]] = []
    for d_row in dish_rows:
        dish = _format_dish(d_row)
        safe, reason = check_dish_safety(
            user_diet=user["diet"],
            user_allergens=user["allergens"],
            dish_veg_type=dish["veg_type"],
            jain_friendly=dish["jain_friendly"],
            dish_allergens=dish["allergens"],
        )
        dish["eta_minutes"] = calculate_eta_minutes(
            prep_minutes=dish["prep_minutes"],
            rest_lat=rest["lat"],
            rest_lng=rest["lng"],
            user_lat=user["lat"],
            user_lng=user["lng"],
            city=rest["city"],
        )
        dish["safe_for_user"] = safe
        dish["restriction_reason"] = reason
        menu_dishes.append(dish)

    return {"restaurant": rest, "dishes": menu_dishes}


def add_to_cart(
    conn: sqlite3.Connection,
    user: dict[str, Any],
    dish_id: str,
    quantity: int = 1,
) -> dict[str, Any]:
    """Add a dish to the user's cart after enforcing open, diet, allergen, and single-restaurant rules."""
    if quantity < 1:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Quantity must be at least 1")

    d_row = conn.execute("SELECT * FROM dishes WHERE id = ?", (dish_id,)).fetchone()
    if not d_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dish not found")

    r_row = conn.execute("SELECT * FROM restaurants WHERE id = ?", (d_row["restaurant_id"],)).fetchone()
    if not r_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Restaurant not found")

    open_ok, open_reason = validate_restaurant_open(bool(r_row["is_open"]))
    if not open_ok:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=open_reason)

    dish = _format_dish(d_row)
    safe, safety_reason = check_dish_safety(
        user_diet=user["diet"],
        user_allergens=user["allergens"],
        dish_veg_type=dish["veg_type"],
        jain_friendly=dish["jain_friendly"],
        dish_allergens=dish["allergens"],
    )
    if not safe:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=safety_reason)

    existing_rest = conn.execute(
        "SELECT DISTINCT restaurant_id FROM cart_items WHERE user_id = ?",
        (user["id"],),
    ).fetchone()
    if existing_rest and existing_rest["restaurant_id"] != dish["restaurant_id"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cart already contains items from another restaurant. Clear cart before switching restaurants.",
        )

    existing_item = conn.execute(
        "SELECT quantity FROM cart_items WHERE user_id = ? AND dish_id = ?",
        (user["id"], dish_id),
    ).fetchone()
    if existing_item:
        new_qty = int(existing_item["quantity"]) + int(quantity)
        conn.execute(
            "UPDATE cart_items SET quantity = ? WHERE user_id = ? AND dish_id = ?",
            (new_qty, user["id"], dish_id),
        )
    else:
        conn.execute(
            "INSERT INTO cart_items (user_id, dish_id, restaurant_id, quantity) VALUES (?, ?, ?, ?)",
            (user["id"], dish_id, dish["restaurant_id"], int(quantity)),
        )

    return get_cart(conn, user)


def get_cart(conn: sqlite3.Connection, user: dict[str, Any]) -> dict[str, Any]:
    """Return the user's isolated cart with subtotal, ETA, budget, and high-value flags."""
    rows = conn.execute(
        """
        SELECT c.quantity, d.*, r.name AS restaurant_name, r.city AS restaurant_city,
               r.lat AS restaurant_lat, r.lng AS restaurant_lng, r.is_open AS restaurant_is_open
        FROM cart_items c
        JOIN dishes d ON d.id = c.dish_id
        JOIN restaurants r ON r.id = c.restaurant_id
        WHERE c.user_id = ?
        ORDER BY d.id ASC
        """,
        (user["id"],),
    ).fetchall()

    if not rows:
        return {
            "restaurant_id": None,
            "restaurant_name": None,
            "items": [],
            "subtotal": 0.0,
            "eta_minutes": 0,
            "budget": float(user["budget"]),
            "exceeds_budget": False,
            "requires_high_value_confirmation": False,
        }

    items: list[dict[str, Any]] = []
    subtotal = 0.0
    max_eta = 0

    for row in rows:
        qty = int(row["quantity"])
        price = float(row["price"])
        line_total = round(price * qty, 2)
        subtotal += line_total
        eta = calculate_eta_minutes(
            prep_minutes=int(row["prep_minutes"]),
            rest_lat=float(row["restaurant_lat"]),
            rest_lng=float(row["restaurant_lng"]),
            user_lat=user["lat"],
            user_lng=user["lng"],
            city=row["restaurant_city"],
        )
        max_eta = max(max_eta, eta)
        items.append(
            {
                "dish_id": row["id"],
                "name": row["name"],
                "veg_type": row["veg_type"],
                "price": price,
                "quantity": qty,
                "line_total": line_total,
                "prep_minutes": int(row["prep_minutes"]),
            }
        )

    subtotal = round(subtotal, 2)
    return {
        "restaurant_id": rows[0]["restaurant_id"],
        "restaurant_name": rows[0]["restaurant_name"],
        "items": items,
        "subtotal": subtotal,
        "eta_minutes": max_eta,
        "budget": float(user["budget"]),
        "exceeds_budget": subtotal > float(user["budget"]),
        "requires_high_value_confirmation": subtotal > HIGH_VALUE_THRESHOLD,
    }


def clear_cart(conn: sqlite3.Connection, user: dict[str, Any]) -> dict[str, Any]:
    """Empty the user's cart."""
    conn.execute("DELETE FROM cart_items WHERE user_id = ?", (user["id"],))
    return get_cart(conn, user)


def update_cart_item(conn: sqlite3.Connection, user: dict[str, Any], dish_id: str, quantity: int) -> dict[str, Any]:
    """Set exact quantity for a cart item or remove it if quantity <= 0."""
    if quantity <= 0:
        conn.execute("DELETE FROM cart_items WHERE user_id = ? AND dish_id = ?", (user["id"], dish_id))
        return get_cart(conn, user)

    existing = conn.execute(
        "SELECT quantity FROM cart_items WHERE user_id = ? AND dish_id = ?",
        (user["id"], dish_id),
    ).fetchone()
    if existing:
        conn.execute(
            "UPDATE cart_items SET quantity = ? WHERE user_id = ? AND dish_id = ?",
            (int(quantity), user["id"], dish_id),
        )
        return get_cart(conn, user)
    return add_to_cart(conn, user, dish_id=dish_id, quantity=quantity)


def preview_order(conn: sqlite3.Connection, user: dict[str, Any]) -> dict[str, Any]:
    """Create a single-use, 5-minute TTL confirmation snapshot for the user's cart."""
    cart = get_cart(conn, user)
    if not cart["items"]:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cart is empty")

    r_row = conn.execute("SELECT * FROM restaurants WHERE id = ?", (cart["restaurant_id"],)).fetchone()
    if not r_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Restaurant not found")

    open_ok, open_reason = validate_restaurant_open(bool(r_row["is_open"]))
    if not open_ok:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=open_reason)

    now = _utc_now()
    expires_at = now + timedelta(minutes=CONFIRMATION_TTL_MINUTES)
    confirmation_id = f"CONF_{uuid.uuid4().hex[:16]}"
    requires_hv = cart["subtotal"] > HIGH_VALUE_THRESHOLD

    conn.execute(
        """
        INSERT INTO order_confirmations (
            confirmation_id, user_id, restaurant_id, snapshot_json, total_amount,
            eta_minutes, exceeds_budget, requires_high_value_confirmation, created_at, expires_at, used
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
        """,
        (
            confirmation_id,
            user["id"],
            cart["restaurant_id"],
            json.dumps(cart["items"]),
            cart["subtotal"],
            cart["eta_minutes"],
            1 if cart["exceeds_budget"] else 0,
            1 if requires_hv else 0,
            _iso(now),
            _iso(expires_at),
        ),
    )

    return {
        "confirmation_id": confirmation_id,
        "expires_at": _iso(expires_at),
        "restaurant_id": cart["restaurant_id"],
        "restaurant_name": cart["restaurant_name"],
        "items": cart["items"],
        "subtotal": cart["subtotal"],
        "total": cart["subtotal"],
        "eta_minutes": cart["eta_minutes"],
        "exceeds_budget": cart["exceeds_budget"],
        "requires_high_value_confirmation": requires_hv,
    }


def place_order(
    conn: sqlite3.Connection,
    user: dict[str, Any],
    confirmation_id: str,
    high_value_confirmed: bool = False,
    delivery_address: Optional[str] = None,
) -> dict[str, Any]:
    """Place an order using a valid, unused, unexpired confirmation_id belonging to the user."""
    if not confirmation_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="confirmation_id is required")

    conf = conn.execute(
        "SELECT * FROM order_confirmations WHERE confirmation_id = ? AND user_id = ?",
        (confirmation_id, user["id"]),
    ).fetchone()
    if not conf:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid confirmation_id")

    if int(conf["used"]) != 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="confirmation_id has already been used")

    now = _utc_now()
    if now > _parse_iso(conf["expires_at"]):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="confirmation_id has expired")

    r_row = conn.execute("SELECT * FROM restaurants WHERE id = ?", (conf["restaurant_id"],)).fetchone()
    if not r_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Restaurant not found")

    open_ok, open_reason = validate_restaurant_open(bool(r_row["is_open"]))
    if not open_ok:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=open_reason)

    total_amount = float(conf["total_amount"])
    if total_amount > HIGH_VALUE_THRESHOLD and not high_value_confirmed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Order exceeds ₹2,000 and requires high_value_confirmed=true",
        )

    order_id = f"ORD_{uuid.uuid4().hex[:12]}"
    now_iso = _iso(now)

    conn.execute(
        "UPDATE order_confirmations SET used = 1 WHERE confirmation_id = ?",
        (confirmation_id,),
    )
    conn.execute(
        """
        INSERT INTO orders (
            id, user_id, restaurant_id, restaurant_name, items_json,
            total_amount, eta_minutes, status, delivery_address, placed_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'PLACED', ?, ?, ?)
        """,
        (
            order_id,
            user["id"],
            conf["restaurant_id"],
            r_row["name"],
            conf["snapshot_json"],
            total_amount,
            int(conf["eta_minutes"]),
            delivery_address,
            now_iso,
            now_iso,
        ),
    )
    conn.execute("DELETE FROM cart_items WHERE user_id = ?", (user["id"],))

    row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    return _format_order(row)


def _compute_simulated_status(placed_at_iso: str, current_status: str) -> str:
    if current_status == "CANCELLED":
        return "CANCELLED"
    elapsed = (_utc_now() - _parse_iso(placed_at_iso)).total_seconds()
    if elapsed < 15:
        return "PLACED"
    if elapsed < 45:
        return "ACCEPTED"
    if elapsed < 120:
        return "PREPARING"
    if elapsed < 240:
        return "OUT_FOR_DELIVERY"
    return "DELIVERED"


def _format_order(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "restaurant_id": row["restaurant_id"],
        "restaurant_name": row["restaurant_name"],
        "items": json.loads(row["items_json"]),
        "total_amount": float(row["total_amount"]),
        "eta_minutes": int(row["eta_minutes"]),
        "status": row["status"],
        "delivery_address": row["delivery_address"],
        "placed_at": row["placed_at"],
        "updated_at": row["updated_at"],
    }


def list_orders(conn: sqlite3.Connection, user: dict[str, Any], limit: int = 20) -> list[dict[str, Any]]:
    """Return the user's orders newest-first with updated simulated statuses."""
    rows = conn.execute(
        "SELECT id FROM orders WHERE user_id = ? ORDER BY placed_at DESC LIMIT ?",
        (user["id"], int(limit)),
    ).fetchall()
    return [get_order(conn, user, r["id"]) for r in rows]


def get_order(conn: sqlite3.Connection, user: dict[str, Any], order_id: str) -> dict[str, Any]:
    """Retrieve an order for the user and advance its simulated lifecycle status."""
    row = conn.execute(
        "SELECT * FROM orders WHERE id = ? AND user_id = ?",
        (order_id, user["id"]),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Order not found")

    simulated = _compute_simulated_status(row["placed_at"], row["status"])
    if simulated != row["status"]:
        now_iso = _iso(_utc_now())
        conn.execute(
            "UPDATE orders SET status = ?, updated_at = ? WHERE id = ?",
            (simulated, now_iso, order_id),
        )
        row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()

    return _format_order(row)


def cancel_order(conn: sqlite3.Connection, user: dict[str, Any], order_id: str) -> dict[str, Any]:
    """Cancel an order unless it is already OUT_FOR_DELIVERY, DELIVERED, or CANCELLED."""
    order = get_order(conn, user, order_id)
    if order["status"] in {"OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot cancel order in '{order['status']}' state",
        )

    now_iso = _iso(_utc_now())
    conn.execute(
        "UPDATE orders SET status = 'CANCELLED', updated_at = ? WHERE id = ? AND user_id = ?",
        (now_iso, order_id, user["id"]),
    )
    row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    return _format_order(row)


def get_user_preference_summary(conn: sqlite3.Connection, user_id: str) -> str:
    """Summarize a user's past order history for personalized Genie suggestions."""
    rows = conn.execute(
        "SELECT restaurant_name, items_json, total_amount FROM orders WHERE user_id = ? AND status != 'CANCELLED' ORDER BY placed_at DESC LIMIT 20",
        (user_id,),
    ).fetchall()
    if not rows:
        return "No past orders yet."

    rest_counts: dict[str, int] = {}
    dish_counts: dict[str, int] = {}
    total_spend = 0.0

    for row in rows:
        r_name = row["restaurant_name"]
        rest_counts[r_name] = rest_counts.get(r_name, 0) + 1
        total_spend += float(row["total_amount"])
        for item in json.loads(row["items_json"]):
            d_name = item.get("name", "")
            if d_name:
                dish_counts[d_name] = dish_counts.get(d_name, 0) + int(item.get("quantity", 1))

    top_rests = [k for k, _ in sorted(rest_counts.items(), key=lambda x: -x[1])[:3]]
    top_dishes = [k for k, _ in sorted(dish_counts.items(), key=lambda x: -x[1])[:3]]
    avg_spend = round(total_spend / len(rows), 2)
    return (
        f"Past orders: {len(rows)}; "
        f"Top restaurant(s): {', '.join(top_rests)}; "
        f"Favorite dish(es): {', '.join(top_dishes)}; "
        f"Typical spend: ₹{avg_spend}"
    )


def get_ist_meal_context() -> dict[str, str]:
    """Return current IST time-of-day meal slot and vibe."""
    ist_now = _utc_now() + timedelta(hours=5, minutes=30)
    hour = ist_now.hour
    if 6 <= hour < 11:
        slot, vibe = "breakfast", "Fresh morning breakfast & filter coffee"
    elif 11 <= hour < 15:
        slot, vibe = "lunch", "Hearty midday lunch bowls & thalis"
    elif 15 <= hour < 19:
        slot, vibe = "evening_snacks", "Crispy evening chaat, snacks & chai"
    elif 19 <= hour < 23:
        slot, vibe = "dinner", "Comforting dinner curries, biryani & desserts"
    else:
        slot, vibe = "late_night", "Quick late-night cravings & comfort bites"
    return {
        "ist_time": ist_now.strftime("%H:%M IST"),
        "meal_slot": slot,
        "vibe": vibe,
    }


def get_suggestions(conn: sqlite3.Connection, user: dict[str, Any], limit: int = 6) -> dict[str, Any]:
    """Return time-of-day contextual food suggestions tailored to user city, diet, and allergens."""
    ctx = get_ist_meal_context()
    slot = ctx["meal_slot"]
    cuisine_hints = {
        "breakfast": ["South Indian", "Cafe", "Healthy"],
        "lunch": ["North Indian", "South Indian", "Biryani", "Healthy"],
        "evening_snacks": ["Street Food", "Cafe", "Desserts", "Fast Food"],
        "dinner": ["North Indian", "Biryani", "Chinese", "Seafood", "Desserts"],
        "late_night": ["Fast Food", "Biryani", "Desserts", "Chinese"],
    }.get(slot, [])

    restaurants = list_restaurants(conn, user, city=user["city"], only_open=True)
    preferred = [r for r in restaurants if any(h.lower() in r["cuisine"].lower() for h in cuisine_hints)]
    pool = preferred if preferred else restaurants

    suggestions: list[dict[str, Any]] = []
    for rest in pool[:limit]:
        top_dish = rest["dishes"][0]
        suggestions.append(
            {
                "restaurant_id": rest["id"],
                "restaurant_name": rest["name"],
                "cuisine": rest["cuisine"],
                "eta_minutes": rest["eta_minutes"],
                "dish_id": top_dish["id"],
                "dish_name": top_dish["name"],
                "price": top_dish["price"],
                "rating": top_dish["rating"],
            }
        )

    return {
        "city": user["city"],
        "diet": user["diet"],
        "meal_slot": ctx["meal_slot"],
        "ist_time": ctx["ist_time"],
        "vibe": ctx["vibe"],
        "preference_summary": get_user_preference_summary(conn, user["id"]),
        "suggestions": suggestions,
    }


def create_group_cart(conn: sqlite3.Connection, user: dict[str, Any]) -> dict[str, Any]:
    """Create a shareable group cart linked to the host user's city and current cart."""
    group_id = f"GRP_{uuid.uuid4().hex[:10]}"
    now_iso = _iso(_utc_now())
    host_cart = get_cart(conn, user)
    rest_id = host_cart["restaurant_id"]

    conn.execute(
        "INSERT INTO group_carts (group_id, host_user_id, city, restaurant_id, created_at) VALUES (?, ?, ?, ?, ?)",
        (group_id, user["id"], user["city"], rest_id, now_iso),
    )
    if host_cart["items"]:
        for item in host_cart["items"]:
            conn.execute(
                "INSERT INTO group_cart_items (group_id, member_name, dish_id, quantity, created_at) VALUES (?, ?, ?, ?, ?)",
                (group_id, user["name"] or "Host", item["dish_id"], item["quantity"], now_iso),
            )
    return get_group_cart(conn, group_id)


def get_group_cart(conn: sqlite3.Connection, group_id: str) -> dict[str, Any]:
    """Return group cart items with contributor names (publicly viewable by group link)."""
    grp = conn.execute("SELECT * FROM group_carts WHERE group_id = ?", (group_id,)).fetchone()
    if not grp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Group cart not found")

    rows = conn.execute(
        """
        SELECT g.member_name, g.quantity, d.id AS dish_id, d.name, d.price, d.restaurant_id, r.name AS restaurant_name
        FROM group_cart_items g
        JOIN dishes d ON d.id = g.dish_id
        JOIN restaurants r ON r.id = d.restaurant_id
        WHERE g.group_id = ?
        ORDER BY g.id ASC
        """,
        (group_id,),
    ).fetchall()

    items: list[dict[str, Any]] = []
    subtotal = 0.0
    rest_name = None
    for row in rows:
        rest_name = row["restaurant_name"]
        line_total = round(float(row["price"]) * int(row["quantity"]), 2)
        subtotal += line_total
        items.append(
            {
                "member_name": row["member_name"],
                "dish_id": row["dish_id"],
                "name": row["name"],
                "price": float(row["price"]),
                "quantity": int(row["quantity"]),
                "line_total": line_total,
            }
        )

    return {
        "group_id": grp["group_id"],
        "host_user_id": grp["host_user_id"],
        "city": grp["city"],
        "restaurant_id": grp["restaurant_id"],
        "restaurant_name": rest_name,
        "items": items,
        "subtotal": round(subtotal, 2),
    }


def add_to_group_cart(
    conn: sqlite3.Connection,
    group_id: str,
    member_name: str,
    dish_id: str,
    quantity: int = 1,
) -> dict[str, Any]:
    """Allow a friend to add a safe item to the shared group cart and sync to host's cart."""
    if quantity < 1:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Quantity must be at least 1")

    grp = conn.execute("SELECT * FROM group_carts WHERE group_id = ?", (group_id,)).fetchone()
    if not grp:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Group cart not found")

    host_row = conn.execute("SELECT * FROM users WHERE id = ?", (grp["host_user_id"],)).fetchone()
    if not host_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Group host not found")
    host_user = _row_to_user(host_row)

    d_row = conn.execute("SELECT * FROM dishes WHERE id = ?", (dish_id,)).fetchone()
    if not d_row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dish not found")

    if grp["restaurant_id"] and grp["restaurant_id"] != d_row["restaurant_id"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Group cart is locked to a different restaurant",
        )

    # Sync into host's cart (enforces open, diet, allergen, and single-restaurant rules)
    add_to_cart(conn, host_user, dish_id=dish_id, quantity=quantity)

    if not grp["restaurant_id"]:
        conn.execute(
            "UPDATE group_carts SET restaurant_id = ? WHERE group_id = ?",
            (d_row["restaurant_id"], group_id),
        )

    conn.execute(
        "INSERT INTO group_cart_items (group_id, member_name, dish_id, quantity, created_at) VALUES (?, ?, ?, ?, ?)",
        (group_id, member_name.strip() or "Friend", dish_id, int(quantity), _iso(_utc_now())),
    )
    return get_group_cart(conn, group_id)
