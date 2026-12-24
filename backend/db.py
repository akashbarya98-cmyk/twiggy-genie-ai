"""SQLite database schema, connection management, and dataset seeding for Twiggy Genie."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from guardrails import sanitize_description

BACKEND_DIR = Path(__file__).resolve().parent
WORKSPACE_ROOT = BACKEND_DIR.parent
DB_PATH = BACKEND_DIR / "twiggy.db"
DATA_DIR = WORKSPACE_ROOT / "data" / "twiggy_genie_v1"


def get_connection() -> sqlite3.Connection:
    """Create a configured SQLite connection."""
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


@contextmanager
def db_session() -> Iterator[sqlite3.Connection]:
    """Context manager yielding a SQLite connection with commit/rollback."""
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Create database tables if they do not exist and seed dataset."""
    with db_session() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS restaurants (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                city TEXT NOT NULL,
                cuisine TEXT NOT NULL,
                description TEXT NOT NULL,
                lat REAL NOT NULL,
                lng REAL NOT NULL,
                rating REAL NOT NULL,
                open_hours TEXT NOT NULL,
                is_open INTEGER NOT NULL,
                price_band INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS dishes (
                id TEXT PRIMARY KEY,
                restaurant_id TEXT NOT NULL REFERENCES restaurants(id),
                name TEXT NOT NULL,
                veg_type TEXT NOT NULL,
                jain_friendly INTEGER NOT NULL,
                spice_level INTEGER NOT NULL,
                allergens_json TEXT NOT NULL,
                price REAL NOT NULL,
                prep_minutes INTEGER NOT NULL,
                rating REAL NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_dishes_restaurant ON dishes(restaurant_id);
            CREATE INDEX IF NOT EXISTS idx_restaurants_city ON restaurants(city);

            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                email TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                diet TEXT NOT NULL DEFAULT 'nonveg',
                allergens_json TEXT NOT NULL DEFAULT '[]',
                city TEXT NOT NULL DEFAULT 'Bengaluru',
                budget REAL NOT NULL DEFAULT 500,
                address TEXT NOT NULL DEFAULT '',
                lat REAL,
                lng REAL,
                is_eval INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS tokens (
                token TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS cart_items (
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                dish_id TEXT NOT NULL REFERENCES dishes(id) ON DELETE CASCADE,
                restaurant_id TEXT NOT NULL REFERENCES restaurants(id),
                quantity INTEGER NOT NULL,
                PRIMARY KEY (user_id, dish_id)
            );

            CREATE TABLE IF NOT EXISTS order_confirmations (
                confirmation_id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                restaurant_id TEXT NOT NULL,
                snapshot_json TEXT NOT NULL,
                total_amount REAL NOT NULL,
                eta_minutes INTEGER NOT NULL,
                exceeds_budget INTEGER NOT NULL,
                requires_high_value_confirmation INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                used INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS orders (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                restaurant_id TEXT NOT NULL,
                restaurant_name TEXT NOT NULL,
                items_json TEXT NOT NULL,
                total_amount REAL NOT NULL,
                eta_minutes INTEGER NOT NULL,
                status TEXT NOT NULL,
                delivery_address TEXT,
                placed_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS chat_sessions (
                session_id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                pending_confirmation_id TEXT,
                active_order_id TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL REFERENCES chat_sessions(session_id) ON DELETE CASCADE,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                tool_calls_json TEXT,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_chat_messages_session ON chat_messages(session_id, id);

            CREATE TABLE IF NOT EXISTS group_carts (
                group_id TEXT PRIMARY KEY,
                host_user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                city TEXT NOT NULL,
                restaurant_id TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS group_cart_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                group_id TEXT NOT NULL REFERENCES group_carts(group_id) ON DELETE CASCADE,
                member_name TEXT NOT NULL,
                dish_id TEXT NOT NULL REFERENCES dishes(id),
                quantity INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )

        rest_count = conn.execute("SELECT COUNT(*) FROM restaurants").fetchone()[0]
        dish_count = conn.execute("SELECT COUNT(*) FROM dishes").fetchone()[0]

        if rest_count == 0:
            _seed_restaurants(conn)
        if dish_count == 0:
            _seed_dishes(conn)

        cols = {row[1] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
        if "address" not in cols:
            conn.execute("ALTER TABLE users ADD COLUMN address TEXT NOT NULL DEFAULT ''")


def _seed_restaurants(conn: sqlite3.Connection) -> None:
    path = DATA_DIR / "restaurants.json"
    with path.open("r", encoding="utf-8") as f:
        restaurants = json.load(f)

    rows = [
        (
            r["id"],
            r["name"],
            r["city"],
            r["cuisine"],
            sanitize_description(r.get("description", "")),
            float(r["lat"]),
            float(r["lng"]),
            float(r["rating"]),
            r["open_hours"],
            1 if r["is_open"] else 0,
            int(r["price_band"]),
        )
        for r in restaurants
    ]
    conn.executemany(
        """
        INSERT INTO restaurants (
            id, name, city, cuisine, description, lat, lng, rating, open_hours, is_open, price_band
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )


def _seed_dishes(conn: sqlite3.Connection) -> None:
    path = DATA_DIR / "dishes.json"
    with path.open("r", encoding="utf-8") as f:
        dishes = json.load(f)

    rows = [
        (
            d["id"],
            d["restaurant_id"],
            d["name"],
            d["veg_type"],
            1 if d["jain_friendly"] else 0,
            int(d["spice_level"]),
            json.dumps(d.get("allergens", [])),
            float(d["price"]),
            int(d["prep_minutes"]),
            float(d["rating"]),
        )
        for d in dishes
    ]
    conn.executemany(
        """
        INSERT INTO dishes (
            id, restaurant_id, name, veg_type, jain_friendly, spice_level, allergens_json, price, prep_minutes, rating
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
