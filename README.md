# Twiggy Genie — AI Food Concierge & Remote MCP Platform

Twiggy Genie is a full-stack AI food-delivery platform built with **FastAPI**, **SQLite**, **Streamable HTTP MCP**, **Gemini / Groq LLM fallback**, and a **React + Vite + Tailwind CSS** web app.

## Live Deployment & Quick Links

- **Live Genie Web App (Vercel):** https://twiggy-genie-ai-jade.vercel.app
- **Live Backend API (Render):** https://twiggy-genie-ai-5xr7.onrender.com
- **Live Streamable HTTP MCP Server:** https://twiggy-genie-ai-5xr7.onrender.com/mcp
- **Health Check:** https://twiggy-genie-ai-5xr7.onrender.com/health
- **Eval Token Endpoint:** `POST https://twiggy-genie-ai-5xr7.onrender.com/api/eval/token`

---

## Feature Checklist

- **M1 — Commerce API & SQLite Dataset:** 120 restaurants (`R001`–`R120`) and 3,000 dishes (`D0001`–`D3000`) with Haversine ETA calculation and time-based order lifecycle simulator (`PLACED` → `ACCEPTED` → `PREPARING` → `OUT_FOR_DELIVERY` → `DELIVERED`).
- **M2 — Code-Level Guardrails:** Strict `jain`/`veg`/`eggetarian`/`nonveg` diet enforcement, case-insensitive substring allergen blocking, closed-restaurant blocking, prompt-injection sanitization, single-restaurant cart, and single-use 5-min TTL `confirmation_id` with `> ₹2,000` double confirmation.
- **M3 — Remote Streamable HTTP MCP Server (`/mcp`):** Stateless Streamable HTTP MCP endpoint with per-user `Authorization: Bearer <token>` middleware and 8 typed tools.
- **M4 — Genie AI Agent & Web App:** 3-column Swiggy/Zomato-inspired React UI with multi-turn session memory, 4-tier LLM fallback, and 1-click preview confirmation.
- **M5 — Auth & Eval Isolation:** `POST /api/auth/signup`, `POST /api/auth/login`, `GET /api/me`, and `POST /api/eval/token` with strict per-user isolation.
- **M6 — Automated Evals & Hidden-Trap Security Tests:** `evals/run_evals.py` and `backend/test_guardrails.py`.
- **G1 — Visible Tool-Call Traces (SSE):** Collapsible inline tool cards (`tool_call`, `tool_result`, `token`, `cart_update`, `done`) with latency & model badges.
- **G2 — Preference Memory:** Injects user's past order favorites and typical spend into Genie's system prompt.
- **G3 — Live Order Tracking (SSE):** `GET /api/orders/{order_id}/stream` updates the animated progress stepper and chat timeline live.
- **Bonus Features:**
  - **Voice Ordering:** Browser Web Speech API (`en-IN` / `hi-IN`) + clean TTS (`stripForSpeech`).
  - **Hinglish Support:** Seamless English & Hinglish understanding and replies.
  - **IST Time-of-Day Suggestions:** Contextual meal-slot strip (`GET /api/suggestions`).
  - **Group Orders:** Shareable `/?group=<group_id>` link syncing friend additions into the host's cart.

---

## Local Setup & Run Commands

### 1. Backend Setup
```powershell
python -m pip install -r backend/requirements.txt
copy backend\.env.example backend\.env
# Add your GEMINI_API_KEY and/or GROQ_API_KEY to backend/.env
python -m uvicorn backend.main:app --reload --port 8000
```

### 2. Frontend Setup
```powershell
cd frontend
npm install
npm run dev
```
Or launch both together on Windows:
```powershell
.\start-local.ps1
```

### 3. Tests & Evals
```powershell
python backend/test_guardrails.py
python backend/test_mcp.py        # requires backend running on :8000
python backend/test_agent.py
python evals/run_evals.py --limit 25
```

---

## How to Get a Test Token

**PowerShell (Live Render):**
```powershell
$res = Invoke-RestMethod -Method Post -Uri "https://twiggy-genie-ai-5xr7.onrender.com/api/eval/token" `
  -ContentType "application/json" `
  -Body '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
$res.token
```

**curl (Live Render):**
```bash
curl -s -X POST https://twiggy-genie-ai-5xr7.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

*(For local testing, replace `https://twiggy-genie-ai-5xr7.onrender.com` with `http://127.0.0.1:8000`.)*

---

## How to Connect with MCP Inspector / External Clients

Verified live on **MCP Inspector** with all 8 tools. Connect **MCP Inspector**, **Cursor**, or **Claude Desktop** to:
- **URL:** `https://twiggy-genie-ai-5xr7.onrender.com/mcp`
- **Transport:** `Streamable HTTP`
- **Header:** `Authorization: Bearer <your_token>` (minted via `POST https://twiggy-genie-ai-5xr7.onrender.com/api/eval/token`)

Example `.cursor/mcp.json` / client config:
```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "https://twiggy-genie-ai-5xr7.onrender.com/mcp",
      "headers": {
        "Authorization": "Bearer <your_token>"
      }
    }
  }
}
```

### MCP Tools (`backend/mcp_server.py`)

| Tool | Key Parameters | Enforced Guardrails |
| --- | --- | --- |
| `search_restaurants` | `query`, `cuisine`, `city`, `max_price`, `min_rating`, `max_eta_minutes`, `min_spice`, `only_open`, `limit` | Diet/allergen filtering, sanitized descriptions, Haversine ETA |
| `get_menu` | `restaurant_id` | Per-dish `safe_for_user`, `restriction_reason`, sanitized description |
| `add_to_cart` | `dish_id`, `quantity` | Diet, allergen, `is_open`, single-restaurant cart |
| `view_cart` | *(none)* | User-isolated cart, `exceeds_budget`, `requires_high_value_confirmation` |
| `preview_order` | *(none)* | Single-use 5-min TTL `confirmation_id`, `> ₹2,000` flag |
| `place_order` | `confirmation_id`, `high_value_confirmed` | Valid/unused/unexpired user-bound `confirmation_id`, `> ₹2,000` check |
| `track_order` | `order_id` | User-isolated simulated status progression |
| `cancel_order` | `order_id` | Blocks cancel if `OUT_FOR_DELIVERY` or `DELIVERED` |

---

## M6 Automated Eval Results (`evals/results.json`)

| Metric | Value |
| --- | --- |
| Intents Evaluated | 40 |
| Passed | 39 / 40 |
| Task Success Rate | 97.5% |
| Total Constraint Violations | 0 |
| Avg Tool Calls / Turn | 2.27 |
| Avg Latency | 45642.52 ms |
| P95 Latency | 47077.5 ms |
| Total Estimated Cost | $0.032829 |
| Avg Cost / Intent | $0.000821 |
| Provider / Model Breakdown | `gemini/gemini-3.5-flash-lite: 33`, `groq/openai/gpt-oss-120b: 7` |

**Failed Intents (strict pre-checkout grading):**
- Intent 15 (`chicken biryani for two`): `Did not add item to cart and call preview_order`

### Eval Progression (Before vs After)

| Run | Scope | Passed | Task Success Rate | Constraint Violations | Key Improvements |
| --- | --- | --- | --- | --- | --- |
| **Before (Hardened 25)** | 25 intents | 23 / 25 | 92.0% | 0 | Strict `add_to_cart` + `preview_order` grading, Gemini `thought_signature` fix, 5m circuit breaker |
| **After (Full 40/40)** | 40 intents | 39 / 40 | 97.5% | 0 | Stop-word search recall (`get me a light jain lunch`), `search_restaurants` `limit=5` cap, 30s timeouts + 20s transient cooldown |

---

## Deployment (Render + Vercel) & Live Links

- **Live Frontend (Vercel):** https://twiggy-genie-ai-jade.vercel.app
- **Live Backend & MCP (Render):** https://twiggy-genie-ai-5xr7.onrender.com (`https://twiggy-genie-ai-5xr7.onrender.com/mcp`)

1. **Backend on Render:** Deploy using [Dockerfile](file:///d:/Accio%20Ai/Dockerfile) and [render.yaml](file:///d:/Accio%20Ai/render.yaml). Set `GEMINI_API_KEY` and `GROQ_API_KEY` in the Render dashboard (see [backend/.env.example](file:///d:/Accio%20Ai/backend/.env.example)).
2. **Frontend on Vercel:** Deploy `frontend/` (uses [frontend/vercel.json](file:///d:/Accio%20Ai/frontend/vercel.json) for SPA rewrites) and set `VITE_API_BASE_URL` to `https://twiggy-genie-ai-5xr7.onrender.com`.

---

## Seeded Demo Test Logins

| Diet Profile | Email | Password | City | Allergens | Budget |
| --- | --- | --- | --- | --- | --- |
| Veg | `veg@twiggy.demo` | `demo1234` | Bengaluru | `peanut` | ₹500 |
| Jain | `jain@twiggy.demo` | `demo1234` | Mumbai | *(none)* | ₹600 |
| Non-Veg | `nonveg@twiggy.demo` | `demo1234` | Chennai | `shellfish` | ₹800 |

---

## AI Usage Log

- **Runtime LLMs:** `google-genai` (`gemini-3.8-flash` / `gemini-3.5-flash-lite`) with automatic fallback to `groq` (`openai/gpt-oss-120b` / `openai/gpt-oss-20b`), protected by a circuit breaker and 30s request timeouts.
- **Development & Verification:** AI coding assistance was used to scaffold the FastAPI/React architecture, author the 15 hidden-trap security tests (`backend/test_guardrails.py`), and iterate on the 40-intent M6 eval suite (`evals/run_evals.py`). All code-level guardrails, SQLite schema, and eval metrics were verified locally via automated tests.
