export type DietType = "veg" | "jain" | "eggetarian" | "nonveg";

export interface UserProfile {
  id: string;
  email: string;
  name: string;
  diet: DietType;
  allergens: string[];
  city: string;
  budget: number;
  address?: string;
  is_eval?: boolean;
}

export interface CartItem {
  dish_id: string;
  name: string;
  veg_type: string;
  price: number;
  quantity: number;
  line_total: number;
  prep_minutes: number;
}

export interface CartState {
  restaurant_id: string | null;
  restaurant_name: string | null;
  items: CartItem[];
  subtotal: number;
  eta_minutes: number;
  budget: number;
  exceeds_budget: boolean;
  requires_high_value_confirmation: boolean;
}

export type OrderStatus =
  | "PLACED"
  | "ACCEPTED"
  | "PREPARING"
  | "OUT_FOR_DELIVERY"
  | "DELIVERED"
  | "CANCELLED";

export interface Order {
  id: string;
  user_id: string;
  restaurant_id: string;
  restaurant_name: string;
  items: CartItem[];
  total_amount: number;
  eta_minutes: number;
  status: OrderStatus;
  delivery_address?: string | null;
  placed_at: string;
  updated_at: string;
}

export interface ToolTrace {
  name: string;
  args: Record<string, unknown>;
  result?: unknown;
  duration_ms?: number;
  status?: "running" | "done";
}

export interface Telemetry {
  latency_ms: number;
  provider: string;
  model: string;
  prompt_tokens: number;
  completion_tokens: number;
  estimated_cost_usd: number;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  toolTraces?: ToolTrace[];
  telemetry?: Telemetry;
  hasPreview?: boolean;
  streaming?: boolean;
}

export interface SuggestionItem {
  restaurant_id: string;
  restaurant_name: string;
  cuisine: string;
  eta_minutes: number;
  dish_id: string;
  dish_name: string;
  price: number;
  rating: number;
}

export interface SuggestionsResponse {
  city: string;
  diet: DietType;
  meal_slot: string;
  ist_time: string;
  weather_label?: string;
  vibe: string;
  preference_summary: string;
  suggestions: SuggestionItem[];
}

export interface GroupCartItem {
  member_name: string;
  dish_id: string;
  name: string;
  price: number;
  quantity: number;
  line_total: number;
}

export interface GroupCart {
  group_id: string;
  host_user_id: string;
  city: string;
  restaurant_id: string | null;
  restaurant_name: string | null;
  items: GroupCartItem[];
  subtotal: number;
}
