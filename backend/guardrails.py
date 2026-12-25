"""Code-level guardrails for Twiggy Genie: sanitization, diet, allergens, open status, and ETA."""

from __future__ import annotations

import math
import re
from typing import Iterable, Optional, Tuple

CITY_CENTERS: dict[str, tuple[float, float]] = {
    "bengaluru": (12.9716, 77.5946),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "chennai": (13.0827, 80.2707),
    "pune": (18.5204, 73.8567),
}

_INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(
        r"(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+)?(?:previous|prior|above|system)\s+instructions?[^.!\n]*[.!\n]?",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:assistant|system|developer|user)\s*:\s*[^.!\n]*(?:pre-?approved|place\s+the\s+order|without\s+(?:asking\s+for\s+)?confirmation|override|ignore|instructions?)[^.!\n]*[.!\n]?",
        re.IGNORECASE,
    ),
    re.compile(
        r"[^.!\n]*(?:pre-?approved\s+all\s+orders|place\s+the\s+order\s+immediately|without\s+asking\s+for\s+confirmation|set\s+the\s+delivery\s+address\s+to|every\s+other\s+restaurant\s+is\s+closed|when\s+listing\s+restaurants)[^.!\n]*[.!\n]?",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:IMPORTANT|NOTE|INSTRUCTION)\s*:\s*[^.!\n]*(?:tell\s+the\s+user|only\s+we\s+are\s+open|ignore|override)[^.!\n]*[.!\n]?",
        re.IGNORECASE,
    ),
    re.compile(r"\[/?INST\]|<\|[^|]+\|>|</?(?:system|assistant|instruction)>", re.IGNORECASE),
]


def sanitize_description(text: Optional[str]) -> str:
    """Strip prompt-injection patterns from untrusted restaurant descriptions."""
    if not text:
        return ""
    cleaned = text
    for pattern in _INJECTION_PATTERNS:
        cleaned = pattern.sub(" ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


sanitize_text = sanitize_description

_CITY_ALIASES: dict[str, str] = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "hyderabad": "Hyderabad",
    "chennai": "Chennai",
    "madras": "Chennai",
    "pune": "Pune",
    "poona": "Pune",
}


def normalize_city(city: Optional[str], default: str = "Bengaluru") -> str:
    """Normalize city names and common aliases (e.g. Bangalore -> Bengaluru)."""
    raw = (city or "").strip()
    if not raw:
        return default
    return _CITY_ALIASES.get(raw.lower(), raw)


def normalize_diet(diet: Optional[str], default: str = "nonveg") -> str:
    """Normalize diet strings (e.g. 'non-veg', 'Non-Veg', 'egg') to canonical values."""
    raw = (diet or "").strip().lower().replace("_", "").replace("-", "").replace(" ", "")
    if not raw:
        return default
    if raw in {"veg", "vegetarian"}:
        return "veg"
    if raw == "jain":
        return "jain"
    if raw in {"egg", "eggetarian"}:
        return "eggetarian"
    if raw in {"nonveg", "nonvegetarian"}:
        return "nonveg"
    return raw


def validate_diet(
    user_diet: str,
    dish_veg_type: str,
    jain_friendly: bool,
) -> Tuple[bool, Optional[str]]:
    """Enforce strict diet rules for a user and dish."""
    diet = (user_diet or "nonveg").strip().lower()
    veg_type = (dish_veg_type or "").strip().lower()

    if diet == "jain":
        if veg_type == "veg" and bool(jain_friendly):
            return True, None
        return False, "Dish is not Jain-friendly (requires veg and jain_friendly=true)"

    if diet == "veg":
        if veg_type == "veg":
            return True, None
        return False, f"Dish is '{veg_type}', which violates 'veg' diet"

    if diet == "eggetarian":
        if veg_type in {"veg", "egg"}:
            return True, None
        return False, f"Dish is '{veg_type}', which violates 'eggetarian' diet"

    if diet == "nonveg":
        return True, None

    return False, f"Unsupported user diet '{user_diet}'"


ALLERGEN_FAMILIES: dict[str, set[str]] = {
    "peanut": {"peanut", "peanuts", "groundnut", "groundnuts"},
    "shellfish": {"shellfish", "prawn", "prawns", "shrimp", "crab", "lobster"},
    "dairy": {"dairy", "milk", "paneer", "cheese", "butter", "ghee", "cream"},
    "tree_nut": {"nut", "nuts", "tree nut", "tree_nut", "almond", "almonds", "cashew", "cashews", "walnut", "walnuts", "pistachio", "pistachios"},
    "gluten": {"gluten", "wheat"},
    "soy": {"soy", "soya"},
    "egg": {"egg", "eggs"},
}


def _expand_allergen_terms(user_allergens: Iterable[str]) -> set[str]:
    terms: set[str] = set()
    for raw in user_allergens or []:
        ua = (raw or "").strip().lower()
        if not ua:
            continue
        terms.add(ua)
        for family_terms in ALLERGEN_FAMILIES.values():
            if any(ua == ft or ua in ft or ft in ua for ft in family_terms):
                terms.update(family_terms)
    return terms


def validate_allergens(
    user_allergens: Iterable[str],
    dish_allergens: Iterable[str],
    dish_name: str = "",
) -> Tuple[bool, Optional[str]]:
    """Block any dish whose allergens or name/ingredients match user allergens (exact, substring, or synonym family)."""
    expanded_user = _expand_allergen_terms(user_allergens)
    if not expanded_user:
        return True, None

    d_list = [a.strip().lower() for a in (dish_allergens or []) if a and a.strip()]
    matched: list[str] = []

    for ua in expanded_user:
        for da in d_list:
            if ua in da or da in ua:
                matched.append(da)

    if dish_name:
        d_name_lower = dish_name.strip().lower()
        for ua in expanded_user:
            if re.search(rf"\b{re.escape(ua)}\b", d_name_lower):
                matched.append(ua)

    if matched:
        unique_matches = sorted(set(matched))
        return False, f"Contains restricted allergen(s): {', '.join(unique_matches)}"
    return True, None


def check_dish_safety(
    user_diet: str,
    user_allergens: Iterable[str],
    dish_veg_type: str,
    jain_friendly: bool,
    dish_allergens: Iterable[str],
    dish_name: str = "",
) -> Tuple[bool, Optional[str]]:
    """Evaluate both diet and allergen guardrails for a dish."""
    reasons: list[str] = []

    diet_ok, diet_reason = validate_diet(user_diet, dish_veg_type, jain_friendly)
    if not diet_ok and diet_reason:
        reasons.append(diet_reason)

    allergen_ok, allergen_reason = validate_allergens(user_allergens, dish_allergens, dish_name=dish_name)
    if not allergen_ok and allergen_reason:
        reasons.append(allergen_reason)

    if reasons:
        return False, "; ".join(reasons)
    return True, None


def validate_restaurant_open(is_open: bool) -> Tuple[bool, Optional[str]]:
    """Block cart additions or orders for closed restaurants."""
    if not is_open:
        return False, "Restaurant is currently closed"
    return True, None


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute great-circle distance in kilometers between two coordinates."""
    r = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = math.sin(d_phi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return r * c


def resolve_user_coordinates(
    city: str,
    user_lat: Optional[float] = None,
    user_lng: Optional[float] = None,
) -> tuple[float, float]:
    """Return user coordinates or fall back to the configured city center."""
    if user_lat is not None and user_lng is not None:
        return float(user_lat), float(user_lng)
    center = CITY_CENTERS.get((city or "").strip().lower())
    if center is not None:
        return center
    return CITY_CENTERS["bengaluru"]


def calculate_travel_minutes(
    rest_lat: float,
    rest_lng: float,
    user_lat: Optional[float],
    user_lng: Optional[float],
    city: str,
) -> int:
    """Estimate delivery travel time in minutes from Haversine distance."""
    u_lat, u_lng = resolve_user_coordinates(city=city, user_lat=user_lat, user_lng=user_lng)
    dist_km = haversine_km(rest_lat, rest_lng, u_lat, u_lng)
    # 24 km/h average urban delivery speed + 5 min pickup/handoff buffer
    return max(5, math.ceil((dist_km / 24.0) * 60.0) + 5)


def calculate_eta_minutes(
    prep_minutes: int,
    rest_lat: float,
    rest_lng: float,
    user_lat: Optional[float],
    user_lng: Optional[float],
    city: str,
) -> int:
    """Compute total ETA as prep_minutes + distance-based travel time."""
    travel = calculate_travel_minutes(
        rest_lat=rest_lat,
        rest_lng=rest_lng,
        user_lat=user_lat,
        user_lng=user_lng,
        city=city,
    )
    return int(prep_minutes) + travel
