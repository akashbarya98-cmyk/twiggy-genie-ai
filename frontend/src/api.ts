import type {
  CartState,
  DietType,
  GroupCart,
  Order,
  SuggestionsResponse,
  Telemetry,
  ToolTrace,
  UserProfile,
} from "./types";

const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/$/, "") || "";

async function request<T>(
  path: string,
  options: RequestInit = {},
  token?: string | null,
): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(options.headers as Record<string, string> | undefined),
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  const res = await fetch(`${API_BASE}${path}`, { ...options, headers });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const err = await res.json();
      if (err?.detail) detail = String(err.detail);
    } catch {
      // ignore
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export async function createEvalToken(payload: {
  diet: DietType;
  allergens: string[];
  city: string;
  budget: number;
}): Promise<{ token: string }> {
  return request("/api/eval/token", { method: "POST", body: JSON.stringify(payload) });
}

export async function signup(payload: {
  email: string;
  password: string;
  name: string;
  diet: DietType;
  allergens: string[];
  city: string;
  budget: number;
  address?: string;
}): Promise<{ token: string; user: UserProfile }> {
  return request("/api/auth/signup", { method: "POST", body: JSON.stringify(payload) });
}

export async function updateProfile(
  token: string,
  payload: {
    name?: string;
    address?: string;
    city?: string;
    diet?: DietType;
    allergens?: string[];
    budget?: number;
  },
): Promise<UserProfile> {
  return request("/api/profile", { method: "PUT", body: JSON.stringify(payload) }, token);
}

export async function login(payload: {
  email: string;
  password: string;
}): Promise<{ token: string; user: UserProfile }> {
  return request("/api/auth/login", { method: "POST", body: JSON.stringify(payload) });
}

export async function getMe(token: string): Promise<UserProfile> {
  return request("/api/me", {}, token);
}

export async function getCart(token: string): Promise<CartState> {
  return request("/api/cart", {}, token);
}

export async function addToCart(token: string, dish_id: string, quantity = 1): Promise<CartState> {
  return request("/api/cart/add", { method: "POST", body: JSON.stringify({ dish_id, quantity }) }, token);
}

export async function updateCartItem(token: string, dish_id: string, quantity: number): Promise<CartState> {
  return request("/api/cart/update", { method: "POST", body: JSON.stringify({ dish_id, quantity }) }, token);
}

export async function clearCart(token: string): Promise<CartState> {
  return request("/api/cart/clear", { method: "POST" }, token);
}

export async function getOrders(token: string): Promise<Order[]> {
  return request("/api/orders", {}, token);
}

export async function cancelOrder(token: string, orderId: string): Promise<Order> {
  return request(`/api/orders/${orderId}/cancel`, { method: "POST" }, token);
}

export async function getSuggestions(token: string): Promise<SuggestionsResponse> {
  return request("/api/suggestions", {}, token);
}

export async function createGroupCart(token: string): Promise<GroupCart> {
  return request("/api/group-cart/create", { method: "POST" }, token);
}

export async function getGroupCart(groupId: string): Promise<GroupCart> {
  return request(`/api/group-cart/${groupId}`);
}

export async function addToGroupCart(
  groupId: string,
  payload: { member_name: string; dish_id: string; quantity: number },
): Promise<GroupCart> {
  return request(`/api/group-cart/${groupId}/add`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export interface RestaurantItem {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  eta_minutes: number;
  dishes: Array<{
    id: string;
    name: string;
    veg_type: string;
    price: number;
    rating: number;
    eta_minutes: number;
  }>;
}

export async function searchRestaurants(
  token: string,
  params: { city?: string; query?: string } = {},
): Promise<RestaurantItem[]> {
  const qs = new URLSearchParams();
  if (params.city) qs.set("city", params.city);
  if (params.query) qs.set("query", params.query);
  return request(`/api/restaurants?${qs.toString()}`, {}, token);
}

async function consumeSSE(
  res: Response,
  onEvent: (event: string, data: unknown) => void,
  signal?: AbortSignal,
): Promise<void> {
  if (!res.body) return;
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    if (signal?.aborted) break;
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const blocks = buffer.split("\n\n");
    buffer = blocks.pop() ?? "";

    for (const block of blocks) {
      let eventName = "message";
      const dataLines: string[] = [];
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) {
          eventName = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          dataLines.push(line.slice(5).trim());
        }
      }
      if (dataLines.length > 0) {
        const raw = dataLines.join("\n");
        try {
          onEvent(eventName, JSON.parse(raw));
        } catch {
          onEvent(eventName, raw);
        }
      }
    }
  }
}

export interface ChatStreamCallbacks {
  onToolCall?: (data: { name: string; args: Record<string, unknown> }) => void;
  onToolResult?: (data: ToolTrace) => void;
  onCartUpdate?: (cart: CartState) => void;
  onToken?: (text: string) => void;
  onDone?: (payload: {
    session_id: string;
    reply: string;
    tool_calls: ToolTrace[];
    cart: CartState;
    active_order: Order | null;
    telemetry: Telemetry;
  }) => void;
  onError?: (detail: string) => void;
}

export async function streamChat(
  token: string,
  payload: { message: string; session_id?: string | null },
  callbacks: ChatStreamCallbacks,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/chat/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify(payload),
    signal,
  });

  if (!res.ok) {
    throw new Error(`Chat stream failed (HTTP ${res.status})`);
  }

  await consumeSSE(
    res,
    (event, data) => {
      if (event === "tool_call") callbacks.onToolCall?.(data as { name: string; args: Record<string, unknown> });
      else if (event === "tool_result") callbacks.onToolResult?.(data as ToolTrace);
      else if (event === "cart_update") callbacks.onCartUpdate?.(data as CartState);
      else if (event === "token") callbacks.onToken?.((data as { text: string }).text);
      else if (event === "done") callbacks.onDone?.(data as Parameters<NonNullable<ChatStreamCallbacks["onDone"]>>[0]);
      else if (event === "error") callbacks.onError?.((data as { detail: string }).detail);
    },
    signal,
  );
}

export async function streamOrderStatus(
  token: string,
  orderId: string,
  onStatus: (order: Order) => void,
  onDone?: (order: Order) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/orders/${orderId}/stream`, {
    headers: { Authorization: `Bearer ${token}` },
    signal,
  });
  if (!res.ok) return;
  await consumeSSE(
    res,
    (event, data) => {
      if (event === "status") onStatus(data as Order);
      else if (event === "done") onDone?.(data as Order);
    },
    signal,
  );
}
