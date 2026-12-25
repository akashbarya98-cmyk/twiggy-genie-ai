import React, { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Bot,
  Check,
  Clock,
  Copy,
  Flame,
  LogIn,
  LogOut,
  MessageSquarePlus,
  Mic,
  MicOff,
  Minus,
  Pencil,
  Plus,
  Send,
  ShoppingBag,
  Sparkles,
  Trash2,
  UserPlus,
  Users,
  Volume2,
  VolumeX,
  XCircle,
} from "lucide-react";
import {
  addToCart,
  cancelOrder,
  clearCart,
  createEvalToken,
  createGroupCart,
  getCart,
  getMe,
  getOrders,
  getSuggestions,
  login,
  signup,
  streamChat,
  streamOrderStatus,
  updateCartItem,
  updateProfile,
} from "./api";
import { GroupOrderJoinView } from "./components/GroupOrderJoinView";
import { MarkdownText } from "./components/MarkdownText";
import { ToolTraceList } from "./components/ToolTraceList";
import type {
  CartState,
  ChatMessage,
  DietType,
  GroupCart,
  Order,
  OrderStatus,
  SuggestionsResponse,
  UserProfile,
} from "./types";
import { isSpeechRecognitionSupported, speakText } from "./utils/speech";

const DEMO_PRESETS: Array<{
  label: string;
  diet: DietType;
  allergens: string[];
  city: string;
  budget: number;
}> = [
  { label: "Veg • No Peanuts • Bengaluru (₹500)", diet: "veg", allergens: ["peanut"], city: "Bengaluru", budget: 500 },
  { label: "Jain • Mumbai (₹600)", diet: "jain", allergens: [], city: "Mumbai", budget: 600 },
  {
    label: "Non-Veg • Shellfish Allergy • Chennai (₹800)",
    diet: "nonveg",
    allergens: ["shellfish"],
    city: "Chennai",
    budget: 800,
  },
];

const STARTER_PROMPTS = [
  "Order something spicy under ₹300, no peanuts",
  "Bhai kuch Jain aur halka lunch mangwa do",
  "What's my usual?",
  "I want prawn curry",
];

const ORDER_STEPS: OrderStatus[] = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];

const DATASET_CITIES = ["Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune"];

const EMPTY_CART: CartState = {
  restaurant_id: null,
  restaurant_name: null,
  items: [],
  subtotal: 0,
  eta_minutes: 0,
  budget: 500,
  exceeds_budget: false,
  requires_high_value_confirmation: false,
};

export function App() {
  const initialGroupParam =
    typeof window !== "undefined" ? new URLSearchParams(window.location.search).get("group") : null;

  const [groupIdView, setGroupIdView] = useState<string | null>(initialGroupParam);
  const [token, setToken] = useState<string | null>(() => localStorage.getItem("twiggy_token"));
  const [user, setUser] = useState<UserProfile | null>(null);
  const [cart, setCart] = useState<CartState>(EMPTY_CART);
  const [orders, setOrders] = useState<Order[]>([]);
  const [suggestions, setSuggestions] = useState<SuggestionsResponse | null>(null);
  const [groupCart, setGroupCart] = useState<GroupCart | null>(null);

  const [sessionId, setSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([
    {
      id: "welcome",
      role: "assistant",
      content:
        "Namaste! I'm **Twiggy Genie** ✨ Tell me what you're craving (in English or Hinglish), and I'll find safe dishes matching your diet & allergies.",
    },
  ]);
  const [input, setInput] = useState("");
  const [isStreaming, setIsStreaming] = useState(false);

  // Auth modal state
  const [authMode, setAuthMode] = useState<"closed" | "login" | "signup">("closed");
  const [authForm, setAuthForm] = useState({
    name: "",
    email: "",
    password: "",
    diet: "veg" as DietType,
    allergens: "",
    city: "Bengaluru",
    budget: "500",
    address: "",
  });
  const [editProfileOpen, setEditProfileOpen] = useState(false);
  const [editForm, setEditForm] = useState({
    name: "",
    address: "",
    city: "Bengaluru",
    diet: "veg" as DietType,
    allergens: "",
    budget: "500",
  });
  const [authError, setAuthError] = useState<string | null>(null);
  const [copiedToken, setCopiedToken] = useState(false);
  const [copiedGroup, setCopiedGroup] = useState(false);

  // Voice & TTS
  const [speechLang, setSpeechLang] = useState<"en-IN" | "hi-IN">("en-IN");
  const [isListening, setIsListening] = useState(false);
  const [autoSpeak, setAutoSpeak] = useState(false);

  const chatEndRef = useRef<HTMLDivElement | null>(null);
  const activeStreamOrderRef = useRef<string | null>(null);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  const hydrateWorkspace = async (activeToken: string) => {
    const [me, cartData, orderList, sugData] = await Promise.all([
      getMe(activeToken),
      getCart(activeToken),
      getOrders(activeToken),
      getSuggestions(activeToken),
    ]);
    setUser(me);
    setCart(cartData);
    setOrders(orderList);
    setSuggestions(sugData);
  };

  // Auto-initialize with default demo profile if no token exists
  useEffect(() => {
    const init = async () => {
      if (token) {
        try {
          await hydrateWorkspace(token);
          return;
        } catch {
          localStorage.removeItem("twiggy_token");
          setToken(null);
        }
      }
      const preset = DEMO_PRESETS[0];
      const { token: fresh } = await createEvalToken({
        diet: preset.diet,
        allergens: preset.allergens,
        city: preset.city,
        budget: preset.budget,
      });
      localStorage.setItem("twiggy_token", fresh);
      setToken(fresh);
      await hydrateWorkspace(fresh);
    };
    void init();
  }, []);

  // Live SSE Order Status Tracking (G3)
  useEffect(() => {
    if (!token) return;
    const active = orders.find((o) => !["DELIVERED", "CANCELLED"].includes(o.status));
    if (!active) {
      activeStreamOrderRef.current = null;
      return;
    }
    if (activeStreamOrderRef.current === active.id) return;
    activeStreamOrderRef.current = active.id;

    const ctrl = new AbortController();
    let prevStatus: OrderStatus | null = active.status;

    void streamOrderStatus(
      token,
      active.id,
      (updated) => {
        setOrders((prev) => prev.map((o) => (o.id === updated.id ? updated : o)));
        if (prevStatus && prevStatus !== updated.status) {
          prevStatus = updated.status;
          setMessages((prev) => [
            ...prev,
            {
              id: `ord_upd_${Date.now()}`,
              role: "system",
              content: `Order **${updated.id}** (${updated.restaurant_name}) is now **${updated.status.replaceAll("_", " ")}**!`,
            },
          ]);
        }
      },
      (finalOrder) => {
        setOrders((prev) => prev.map((o) => (o.id === finalOrder.id ? finalOrder : o)));
        activeStreamOrderRef.current = null;
      },
      ctrl.signal,
    );

    return () => {
      ctrl.abort();
      activeStreamOrderRef.current = null;
    };
  }, [token, orders.map((o) => `${o.id}:${o.status}`).join(",")]);

  // Live Group Order Sync Polling (every 5s while tab is visible)
  useEffect(() => {
    if (!token || !groupCart) return;
    const timer = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        void getCart(token).then(setCart).catch(() => undefined);
      }
    }, 5000);
    return () => window.clearInterval(timer);
  }, [token, groupCart?.group_id]);

  const handleLogout = async () => {
    localStorage.removeItem("twiggy_token");
    setSessionId(null);
    setGroupCart(null);
    const preset = DEMO_PRESETS[0];
    const { token: fresh } = await createEvalToken({
      diet: preset.diet,
      allergens: preset.allergens,
      city: preset.city,
      budget: preset.budget,
    });
    localStorage.setItem("twiggy_token", fresh);
    setToken(fresh);
    setMessages([
      {
        id: `logout_${Date.now()}`,
        role: "assistant",
        content: `Logged out. Switched to **Instant Demo** (${preset.label}).`,
      },
    ]);
    await hydrateWorkspace(fresh);
  };

  const openEditProfile = () => {
    if (!user) return;
    setEditForm({
      name: user.name,
      address: user.address || "",
      city: user.city,
      diet: user.diet,
      allergens: user.allergens.join(", "),
      budget: String(user.budget),
    });
    setEditProfileOpen(true);
  };

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!token) return;
    const updated = await updateProfile(token, {
      name: editForm.name,
      address: editForm.address,
      city: editForm.city,
      diet: editForm.diet,
      allergens: editForm.allergens
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean),
      budget: Number(editForm.budget) || 500,
    });
    setUser(updated);
    setEditProfileOpen(false);
    await hydrateWorkspace(token);
  };

  const handleSelectDemoPreset = async (preset: (typeof DEMO_PRESETS)[number]) => {
    const { token: fresh } = await createEvalToken({
      diet: preset.diet,
      allergens: preset.allergens,
      city: preset.city,
      budget: preset.budget,
    });
    localStorage.setItem("twiggy_token", fresh);
    setToken(fresh);
    setSessionId(null);
    setGroupCart(null);
    setMessages([
      {
        id: `switch_${Date.now()}`,
        role: "assistant",
        content: `Switched profile to **${preset.label}**. What would you like to order?`,
      },
    ]);
    await hydrateWorkspace(fresh);
  };

  const handleAuthSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setAuthError(null);
    try {
      const res =
        authMode === "login"
          ? await login({ email: authForm.email, password: authForm.password })
          : await signup({
              name: authForm.name,
              email: authForm.email,
              password: authForm.password,
              diet: authForm.diet,
              allergens: authForm.allergens
                .split(",")
                .map((s) => s.trim())
                .filter(Boolean),
              city: authForm.city,
              budget: Number(authForm.budget) || 500,
              address: authForm.address,
            });
      localStorage.setItem("twiggy_token", res.token);
      setToken(res.token);
      setSessionId(null);
      setGroupCart(null);
      setMessages([
        {
          id: `auth_${Date.now()}`,
          role: "assistant",
          content: `Welcome, **${res.user.name}**! (${res.user.city} • ${res.user.diet.toUpperCase()}). What would you like to order?`,
        },
      ]);
      setAuthMode("closed");
      await hydrateWorkspace(res.token);
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "Authentication failed");
    }
  };

  const sendMessage = async (textToSend?: string) => {
    const content = (textToSend ?? input).trim();
    if (!content || !token || isStreaming) return;

    if (!textToSend) setInput("");
    const userMsg: ChatMessage = { id: `u_${Date.now()}`, role: "user", content };
    const assistantId = `a_${Date.now() + 1}`;
    const placeholder: ChatMessage = {
      id: assistantId,
      role: "assistant",
      content: "",
      toolTraces: [],
      streaming: true,
    };

    setMessages((prev) => [...prev, userMsg, placeholder]);
    setIsStreaming(true);

    try {
      await streamChat(
        token,
        { message: content, session_id: sessionId },
        {
          onToolCall: (tc) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId
                  ? {
                      ...m,
                      toolTraces: [...(m.toolTraces || []), { name: tc.name, args: tc.args, status: "running" }],
                    }
                  : m,
              ),
            );
          },
          onToolResult: (tr) => {
            setMessages((prev) =>
              prev.map((m) => {
                if (m.id !== assistantId) return m;
                const traces = [...(m.toolTraces || [])];
                const idx = traces.findIndex((t) => t.name === tr.name && t.status === "running");
                const updatedTrace = { ...tr, status: "done" as const };
                if (idx >= 0) traces[idx] = updatedTrace;
                else traces.push(updatedTrace);
                return {
                  ...m,
                  toolTraces: traces,
                  hasPreview: m.hasPreview || tr.name === "preview_order",
                };
              }),
            );
          },
          onCartUpdate: (updatedCart) => {
            setCart(updatedCart);
          },
          onToken: (chunk) => {
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantId ? { ...m, content: m.content + chunk } : m)),
            );
          },
          onDone: (payload) => {
            setSessionId(payload.session_id);
            setCart(payload.cart);
            if (payload.active_order) {
              const ord = payload.active_order;
              setOrders((prev) => [ord, ...prev.filter((o) => o.id !== ord.id)]);
            }
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId
                  ? {
                      ...m,
                      content: payload.reply,
                      telemetry: payload.telemetry,
                      streaming: false,
                    }
                  : m,
              ),
            );
            if (autoSpeak) {
              speakText(payload.reply, speechLang);
            }
          },
          onError: (detail) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId ? { ...m, content: `Error: ${detail}`, streaming: false } : m,
              ),
            );
          },
        },
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Streaming error";
      setMessages((prev) =>
        prev.map((m) => (m.id === assistantId ? { ...m, content: `Error: ${msg}`, streaming: false } : m)),
      );
    } finally {
      setIsStreaming(false);
    }
  };

  const handleVoiceInput = () => {
    if (!isSpeechRecognitionSupported()) return;
    const w = window as unknown as Record<string, new () => {
      lang: string;
      interimResults: boolean;
      maxAlternatives: number;
      onresult: (e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void;
      onerror: () => void;
      onend: () => void;
      start: () => void;
    }>;
    const Recognition = w.SpeechRecognition || w.webkitSpeechRecognition;
    const rec = new Recognition();
    rec.lang = speechLang;
    rec.interimResults = false;
    rec.maxAlternatives = 1;
    setIsListening(true);
    rec.onresult = (e) => {
      const transcript = e.results[0]?.[0]?.transcript;
      if (transcript) setInput((prev) => (prev ? `${prev} ${transcript}` : transcript));
    };
    rec.onerror = () => setIsListening(false);
    rec.onend = () => setIsListening(false);
    rec.start();
  };

  const handleCartQty = async (dishId: string, delta: number, currentQty: number) => {
    if (!token) return;
    const nextQty = currentQty + delta;
    const updated =
      delta > 0 ? await addToCart(token, dishId, 1) : await updateCartItem(token, dishId, nextQty);
    setCart(updated);
  };

  const handleStartGroupOrder = async () => {
    if (!token) return;
    const grp = await createGroupCart(token);
    setGroupCart(grp);
  };

  const handleCancelOrder = async (orderId: string) => {
    if (!token) return;
    const updated = await cancelOrder(token, orderId);
    setOrders((prev) => prev.map((o) => (o.id === orderId ? updated : o)));
  };

  const handleNewChat = () => {
    setSessionId(null);
    setMessages([
      {
        id: `new_${Date.now()}`,
        role: "assistant",
        content: "Started a fresh conversation! What would you like to eat?",
      },
    ]);
  };

  if (groupIdView) {
    return (
      <GroupOrderJoinView
        groupId={groupIdView}
        token={token}
        onExit={() => {
          window.history.replaceState({}, "", "/");
          setGroupIdView(null);
          if (token) {
            void getCart(token).then(setCart);
            void getOrders(token).then(setOrders);
          }
        }}
      />
    );
  }

  const activeOrder = orders.find((o) => !["DELIVERED", "CANCELLED"].includes(o.status));

  return (
    <div className="flex min-h-screen flex-col bg-slate-50 text-slate-900">
      {/* Top Header */}
      <header className="sticky top-0 z-20 flex items-center justify-between border-b border-slate-200 bg-white px-4 py-3 shadow-xs lg:px-6">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-[#FC8019] to-[#FF5A1F] text-white shadow-sm">
            <Sparkles className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-base font-bold tracking-tight text-slate-900">Twiggy Genie</h1>
            <p className="text-[11px] text-slate-500">AI Food Concierge • Guardrails & Live MCP</p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {user && !user.is_eval && (
            <button
              type="button"
              onClick={() => void handleLogout()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              <LogOut className="h-3.5 w-3.5" /> Log Out
            </button>
          )}
          <button
            type="button"
            onClick={() => setAuthMode("login")}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <LogIn className="h-3.5 w-3.5" /> Log In
          </button>
          <button
            type="button"
            onClick={() => setAuthMode("signup")}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#FC8019] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#FF5A1F]"
          >
            <UserPlus className="h-3.5 w-3.5" /> Sign Up
          </button>
        </div>
      </header>

      {/* 3-Column Desktop Layout */}
      <main className="mx-auto grid w-full max-w-[1440px] flex-1 grid-cols-1 gap-4 p-4 lg:grid-cols-12 lg:p-5">
        {/* LEFT SIDEBAR: Profile, Demo Presets, Past Orders & Live Tracker */}
        <aside className="space-y-4 lg:col-span-3">
          <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-xs font-bold uppercase tracking-wider text-slate-500">Active Profile</h2>
              {token && (
                <button
                  type="button"
                  onClick={() => {
                    void navigator.clipboard.writeText(token);
                    setCopiedToken(true);
                    setTimeout(() => setCopiedToken(false), 1800);
                  }}
                  className="inline-flex items-center gap-1 rounded-md bg-slate-100 px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-200"
                >
                  {copiedToken ? <Check className="h-3 w-3 text-emerald-600" /> : <Copy className="h-3 w-3" />}
                  {copiedToken ? "Copied" : "Copy Token"}
                </button>
              )}
            </div>

            {user ? (
              <div className="space-y-2.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-1.5">
                    <span className="truncate text-sm font-semibold text-slate-900">{user.name}</span>
                    {(user.is_eval || user.id.startsWith("EVAL_")) && (
                      <span className="shrink-0 rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-bold text-amber-800">
                        Instant Demo
                      </span>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={openEditProfile}
                    title="Edit Profile"
                    className="inline-flex shrink-0 items-center gap-1 rounded-md border border-slate-200 px-2 py-1 text-[11px] font-medium text-slate-600 hover:bg-slate-50"
                  >
                    <Pencil className="h-3 w-3" /> Edit
                  </button>
                </div>
                {user.address && <div className="text-xs text-slate-500">{user.address}</div>}
                <div className="flex flex-wrap gap-1.5">
                  <span className="rounded-full bg-orange-100 px-2.5 py-0.5 text-xs font-semibold text-[#FF5A1F]">
                    {user.city}
                  </span>
                  <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-xs font-semibold text-emerald-800 uppercase">
                    {user.diet}
                  </span>
                  <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700">
                    Budget ₹{user.budget}
                  </span>
                  {user.allergens.map((a) => (
                    <span key={a} className="rounded-full bg-red-100 px-2.5 py-0.5 text-xs font-semibold text-red-700">
                      No {a}
                    </span>
                  ))}
                </div>
              </div>
            ) : (
              <div className="text-xs text-slate-500">Loading profile...</div>
            )}

            <div className="mt-4 border-t border-slate-100 pt-3">
              <div className="mb-2 text-[11px] font-bold uppercase tracking-wider text-slate-400">
                Quick Demo Profile
              </div>
              <div className="space-y-1.5">
                {DEMO_PRESETS.map((p) => (
                  <button
                    key={p.label}
                    type="button"
                    onClick={() => void handleSelectDemoPreset(p)}
                    className="w-full rounded-xl border border-slate-200 bg-slate-50/70 px-3 py-2 text-left text-xs font-medium text-slate-700 transition hover:border-[#FC8019] hover:bg-orange-50"
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* Live Order Tracker & Past Orders */}
          <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
            <h2 className="mb-3 text-xs font-bold uppercase tracking-wider text-slate-500">
              Live Order Tracker & History
            </h2>

            {activeOrder && (
              <div className="mb-4 rounded-xl border border-orange-200 bg-orange-50/60 p-3">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold text-slate-900">{activeOrder.restaurant_name}</span>
                  <span className="rounded-full bg-[#FC8019] px-2 py-0.5 text-[10px] font-bold text-white">
                    {activeOrder.status.replaceAll("_", " ")}
                  </span>
                </div>
                <div className="mt-1 text-[11px] text-slate-600">
                  {activeOrder.id} • ₹{activeOrder.total_amount} • ETA {activeOrder.eta_minutes}m
                </div>

                <div className="mt-3 flex items-center justify-between gap-1">
                  {ORDER_STEPS.map((step, i) => {
                    const activeIdx = ORDER_STEPS.indexOf(activeOrder.status);
                    const done = i <= activeIdx;
                    return (
                      <div key={step} className="flex-1">
                        <div className={`h-1.5 rounded-full ${done ? "bg-[#FC8019]" : "bg-slate-200"}`} />
                      </div>
                    );
                  })}
                </div>

                {["PLACED", "ACCEPTED", "PREPARING"].includes(activeOrder.status) && (
                  <button
                    type="button"
                    onClick={() => void handleCancelOrder(activeOrder.id)}
                    className="mt-3 inline-flex w-full items-center justify-center gap-1 rounded-lg border border-red-200 bg-white py-1.5 text-xs font-semibold text-red-600 hover:bg-red-50"
                  >
                    <XCircle className="h-3.5 w-3.5" /> Cancel Order
                  </button>
                )}
              </div>
            )}

            {orders.length === 0 ? (
              <p className="text-xs text-slate-500">No orders placed yet.</p>
            ) : (
              <div className="max-h-56 space-y-2 overflow-y-auto pr-1">
                {orders.map((ord) => (
                  <div key={ord.id} className="rounded-xl border border-slate-100 bg-slate-50 p-2.5 text-xs">
                    <div className="flex items-center justify-between font-semibold text-slate-800">
                      <span>{ord.restaurant_name}</span>
                      <span>₹{ord.total_amount}</span>
                    </div>
                    <div className="mt-0.5 flex items-center justify-between text-[11px] text-slate-500">
                      <span>{ord.id}</span>
                      <span className="font-medium text-slate-700">{ord.status}</span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </aside>

        {/* CENTER PANEL: Contextual Suggestions + Genie Streaming Chat */}
        <section className="flex h-[calc(100vh-7rem)] flex-col rounded-2xl border border-slate-200 bg-white shadow-xs lg:col-span-6">
          {/* Chat Header + Suggestions Strip */}
          <div className="border-b border-slate-100 bg-gradient-to-r from-orange-50/80 to-white px-4 py-2.5">
            <div className="mb-1.5 flex items-center justify-between gap-2 text-xs">
              {suggestions ? (
                <div className="flex flex-wrap items-center gap-2">
                  <span className="inline-flex items-center gap-1.5 font-semibold text-[#FF5A1F]">
                    <Flame className="h-3.5 w-3.5" /> {suggestions.meal_slot.replace("_", " ").toUpperCase()} •{" "}
                    {suggestions.ist_time}
                  </span>
                  {suggestions.weather_label && (
                    <span className="rounded-full bg-sky-100 px-2.5 py-0.5 text-[11px] font-semibold text-sky-800">
                      {suggestions.weather_label}
                    </span>
                  )}
                </div>
              ) : (
                <span className="font-semibold text-[#FF5A1F]">Genie Chat</span>
              )}
              <div className="flex items-center gap-2">
                {suggestions && (
                  <span className="hidden text-[11px] text-slate-500 sm:inline">{suggestions.vibe}</span>
                )}
                <button
                  type="button"
                  onClick={handleNewChat}
                  disabled={isStreaming}
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px] font-semibold text-slate-700 hover:border-[#FC8019] hover:text-[#FF5A1F] disabled:opacity-50"
                >
                  <MessageSquarePlus className="h-3.5 w-3.5" /> New Chat
                </button>
              </div>
            </div>
            {suggestions && (
              <div className="flex gap-2 overflow-x-auto pb-1">
                {suggestions.suggestions.map((s) => (
                  <button
                    key={s.dish_id}
                    type="button"
                    onClick={() =>
                      void sendMessage(`Order ${s.dish_name} from ${s.restaurant_name} (dish ${s.dish_id})`)
                    }
                    className="shrink-0 rounded-full border border-orange-200 bg-white px-3 py-1 text-xs font-medium text-slate-700 shadow-2xs transition hover:border-[#FC8019] hover:text-[#FF5A1F]"
                  >
                    {s.dish_name} • ₹{s.price}
                  </button>
                ))}
              </div>
            )}
          </div>

          {/* Chat Timeline */}
          <div className="flex-1 space-y-4 overflow-y-auto p-4">
            {messages.map((msg) => (
              <div
                key={msg.id}
                className={`flex ${
                  msg.role === "user" ? "justify-end" : msg.role === "system" ? "justify-center" : "justify-start"
                }`}
              >
                {msg.role === "system" ? (
                  <div className="rounded-full border border-orange-200 bg-orange-50 px-3.5 py-1 text-xs text-orange-900">
                    <MarkdownText text={msg.content} />
                  </div>
                ) : msg.role === "user" ? (
                  <div className="max-w-[80%] rounded-2xl rounded-br-sm bg-gradient-to-br from-[#FC8019] to-[#FF5A1F] px-4 py-2.5 text-sm text-white shadow-xs">
                    {msg.content}
                  </div>
                ) : (
                  <div className="max-w-[90%] rounded-2xl rounded-bl-sm border border-slate-200 bg-white p-3.5 shadow-xs">
                    <div className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold text-[#FF5A1F]">
                      <Bot className="h-3.5 w-3.5" /> Twiggy Genie
                    </div>
                    <ToolTraceList traces={msg.toolTraces} telemetry={msg.telemetry} />
                    <MarkdownText text={msg.content || (msg.streaming ? "Thinking..." : "")} />

                    {msg.hasPreview && !msg.streaming && (
                      <div className="mt-3 flex flex-wrap gap-2 border-t border-slate-100 pt-2.5">
                        <button
                          type="button"
                          onClick={() => void sendMessage("Yes, place the order")}
                          className="rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
                        >
                          Yes, Place Order
                        </button>
                        <button
                          type="button"
                          onClick={() => setInput("Please edit my cart: ")}
                          className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                        >
                          Edit Cart
                        </button>
                      </div>
                    )}
                  </div>
                )}
              </div>
            ))}
            <div ref={chatEndRef} />
          </div>

          {/* Starter Chips + Input Bar */}
          <div className="border-t border-slate-100 bg-slate-50/70 p-3">
            <div className="mb-2 flex gap-1.5 overflow-x-auto pb-1">
              {STARTER_PROMPTS.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  onClick={() => void sendMessage(prompt)}
                  className="shrink-0 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-600 hover:border-[#FC8019] hover:text-[#FF5A1F]"
                >
                  {prompt}
                </button>
              ))}
            </div>

            <form
              onSubmit={(e) => {
                e.preventDefault();
                void sendMessage();
              }}
              className="flex items-center gap-2"
            >
              <button
                type="button"
                title="Toggle speech language (en-IN / hi-IN)"
                onClick={() => setSpeechLang((l) => (l === "en-IN" ? "hi-IN" : "en-IN"))}
                className="rounded-lg border border-slate-200 bg-white px-2 py-2 text-[11px] font-bold text-slate-600 hover:bg-slate-100"
              >
                {speechLang === "en-IN" ? "EN" : "HI"}
              </button>

              {isSpeechRecognitionSupported() && (
                <button
                  type="button"
                  onClick={handleVoiceInput}
                  title="Voice input"
                  className={`rounded-lg border p-2 ${
                    isListening
                      ? "border-red-300 bg-red-50 text-red-600"
                      : "border-slate-200 bg-white text-slate-600 hover:bg-slate-100"
                  }`}
                >
                  {isListening ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
                </button>
              )}

              <button
                type="button"
                onClick={() => setAutoSpeak((v) => !v)}
                title="Auto-Speak Replies"
                className={`rounded-lg border p-2 ${
                  autoSpeak
                    ? "border-orange-300 bg-orange-50 text-[#FF5A1F]"
                    : "border-slate-200 bg-white text-slate-600 hover:bg-slate-100"
                }`}
              >
                {autoSpeak ? <Volume2 className="h-4 w-4" /> : <VolumeX className="h-4 w-4" />}
              </button>

              <input
                type="text"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder="Ask Genie in English or Hinglish..."
                className="flex-1 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-sm focus:border-[#FC8019] focus:outline-none"
              />

              <button
                type="submit"
                disabled={isStreaming || !input.trim()}
                className="inline-flex items-center gap-1.5 rounded-xl bg-[#FC8019] px-4 py-2 text-sm font-semibold text-white shadow-xs transition hover:bg-[#FF5A1F] disabled:opacity-50"
              >
                <Send className="h-4 w-4" />
              </button>
            </form>
          </div>
        </section>

        {/* RIGHT PANEL: Live Cart & Group Ordering */}
        <aside className="space-y-4 lg:col-span-3">
          <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
            <div className="mb-3 flex items-center justify-between border-b border-slate-100 pb-2.5">
              <div className="flex items-center gap-2">
                <ShoppingBag className="h-4 w-4 text-[#FC8019]" />
                <h2 className="text-sm font-bold text-slate-900">Live Cart</h2>
              </div>
              {cart.items.length > 0 && token && (
                <button
                  type="button"
                  onClick={() => void clearCart(token).then(setCart)}
                  className="inline-flex items-center gap-1 text-xs text-slate-400 hover:text-red-600"
                >
                  <Trash2 className="h-3.5 w-3.5" /> Clear
                </button>
              )}
            </div>

            {cart.items.length === 0 ? (
              <p className="py-6 text-center text-xs text-slate-500">Your cart is empty. Ask Genie to add dishes!</p>
            ) : (
              <div className="space-y-3">
                <div className="flex items-center justify-between text-xs font-semibold text-slate-700">
                  <span>{cart.restaurant_name}</span>
                  <span className="inline-flex items-center gap-1 text-slate-500">
                    <Clock className="h-3 w-3" /> {cart.eta_minutes}m
                  </span>
                </div>

                <div className="space-y-2">
                  {cart.items.map((item) => (
                    <div
                      key={item.dish_id}
                      className="flex items-center justify-between rounded-xl border border-slate-100 bg-slate-50/80 p-2.5"
                    >
                      <div className="min-w-0 pr-2">
                        <div className="truncate text-xs font-semibold text-slate-800">{item.name}</div>
                        <div className="text-[11px] text-slate-500">₹{item.price} each</div>
                      </div>
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => void handleCartQty(item.dish_id, -1, item.quantity)}
                          className="rounded-md border border-slate-200 bg-white p-1 text-slate-600 hover:bg-slate-100"
                        >
                          <Minus className="h-3 w-3" />
                        </button>
                        <span className="w-4 text-center text-xs font-bold">{item.quantity}</span>
                        <button
                          type="button"
                          onClick={() => void handleCartQty(item.dish_id, 1, item.quantity)}
                          className="rounded-md border border-slate-200 bg-white p-1 text-[#FC8019] hover:bg-orange-50"
                        >
                          <Plus className="h-3 w-3" />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>

                {cart.exceeds_budget && (
                  <div className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-2 text-xs text-amber-800">
                    <AlertTriangle className="h-4 w-4 shrink-0" />
                    <span>Exceeds your ₹{cart.budget} budget</span>
                  </div>
                )}

                {cart.requires_high_value_confirmation && (
                  <div className="flex items-center gap-2 rounded-lg border border-red-200 bg-red-50 px-2.5 py-2 text-xs text-red-700">
                    <AlertTriangle className="h-4 w-4 shrink-0" />
                    <span>High-value order (&gt; ₹2,000): double confirmation required</span>
                  </div>
                )}

                <div className="flex items-center justify-between border-t border-slate-100 pt-3 text-sm font-bold text-slate-900">
                  <span>Subtotal</span>
                  <span>₹{cart.subtotal}</span>
                </div>

                <button
                  type="button"
                  disabled={isStreaming}
                  onClick={() => void sendMessage("Preview my current cart so I can place the order")}
                  className="w-full rounded-xl bg-gradient-to-r from-[#FC8019] to-[#FF5A1F] py-2.5 text-xs font-semibold text-white shadow-xs transition hover:opacity-95 disabled:opacity-50"
                >
                  Preview & Checkout
                </button>
              </div>
            )}
          </div>

          {/* Group Order Section */}
          <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
            <div className="mb-2 flex items-center gap-2">
              <Users className="h-4 w-4 text-[#FC8019]" />
              <h2 className="text-sm font-bold text-slate-900">Group Order</h2>
            </div>
            <p className="mb-3 text-xs text-slate-500">
              Share a link so friends can add items to your cart from the same restaurant.
            </p>
            <button
              type="button"
              onClick={() => void handleStartGroupOrder()}
              className="w-full rounded-xl bg-slate-900 py-2 text-xs font-semibold text-white hover:bg-slate-800"
            >
              Start Group Order
            </button>

            {groupCart && (
              <div className="mt-3 space-y-2 rounded-xl border border-orange-200 bg-orange-50/70 p-3 text-xs">
                <div className="font-semibold text-slate-800">Group Link Ready ({groupCart.group_id})</div>
                <div className="flex items-center gap-1.5">
                  <input
                    readOnly
                    value={`${window.location.origin}/?group=${groupCart.group_id}`}
                    className="flex-1 rounded-md border border-slate-200 bg-white px-2 py-1 font-mono text-[11px]"
                  />
                  <button
                    type="button"
                    onClick={() => {
                      void navigator.clipboard.writeText(`${window.location.origin}/?group=${groupCart.group_id}`);
                      setCopiedGroup(true);
                      setTimeout(() => setCopiedGroup(false), 1800);
                    }}
                    className="rounded-md bg-[#FC8019] px-2 py-1 font-semibold text-white"
                  >
                    {copiedGroup ? "Copied" : "Copy"}
                  </button>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    window.history.replaceState({}, "", `/?group=${groupCart.group_id}`);
                    setGroupIdView(groupCart.group_id);
                  }}
                  className="text-[11px] font-semibold text-[#FF5A1F] underline"
                >
                  Open Group Join View →
                </button>
              </div>
            )}
          </div>
        </aside>
      </main>

      {/* Auth Modal */}
      {authMode !== "closed" && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-xl">
            <div className="mb-4 flex items-center justify-between">
              <h3 className="text-lg font-bold text-slate-900">
                {authMode === "login" ? "Log In to Twiggy Genie" : "Create Account"}
              </h3>
              <button
                type="button"
                onClick={() => setAuthMode("closed")}
                className="text-sm text-slate-400 hover:text-slate-700"
              >
                ✕
              </button>
            </div>
            {authError && (
              <div className="mb-3 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">{authError}</div>
            )}
            <form onSubmit={(e) => void handleAuthSubmit(e)} className="space-y-3">
              {authMode === "signup" && (
                <input
                  required
                  placeholder="Full Name"
                  value={authForm.name}
                  onChange={(e) => setAuthForm({ ...authForm, name: e.target.value })}
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
                />
              )}
              <input
                required
                type="email"
                placeholder="Email"
                value={authForm.email}
                onChange={(e) => setAuthForm({ ...authForm, email: e.target.value })}
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
              />
              <input
                required
                type="password"
                placeholder="Password"
                value={authForm.password}
                onChange={(e) => setAuthForm({ ...authForm, password: e.target.value })}
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
              />
              {authMode === "signup" && (
                <>
                  <input
                    placeholder="Delivery Address (e.g. Indiranagar, Bengaluru)"
                    value={authForm.address}
                    onChange={(e) => setAuthForm({ ...authForm, address: e.target.value })}
                    className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
                  />
                  <div className="grid grid-cols-2 gap-2">
                    <select
                      value={authForm.diet}
                      onChange={(e) => setAuthForm({ ...authForm, diet: e.target.value as DietType })}
                      className="rounded-lg border border-slate-200 px-3 py-2 text-sm"
                    >
                      <option value="veg">Veg</option>
                      <option value="jain">Jain</option>
                      <option value="eggetarian">Eggetarian</option>
                      <option value="nonveg">Non-Veg</option>
                    </select>
                    <select
                      value={authForm.city}
                      onChange={(e) => setAuthForm({ ...authForm, city: e.target.value })}
                      className="rounded-lg border border-slate-200 px-3 py-2 text-sm"
                    >
                      {DATASET_CITIES.map((c) => (
                        <option key={c} value={c}>
                          {c}
                        </option>
                      ))}
                    </select>
                    <input
                      placeholder="Allergens (comma-sep)"
                      value={authForm.allergens}
                      onChange={(e) => setAuthForm({ ...authForm, allergens: e.target.value })}
                      className="rounded-lg border border-slate-200 px-3 py-2 text-sm"
                    />
                    <input
                      type="number"
                      placeholder="Budget (₹)"
                      value={authForm.budget}
                      onChange={(e) => setAuthForm({ ...authForm, budget: e.target.value })}
                      className="rounded-lg border border-slate-200 px-3 py-2 text-sm"
                    />
                  </div>
                </>
              )}
              <button
                type="submit"
                className="w-full rounded-xl bg-[#FC8019] py-2.5 text-sm font-semibold text-white hover:bg-[#FF5A1F]"
              >
                {authMode === "login" ? "Log In" : "Sign Up"}
              </button>
            </form>
          </div>
        </div>
      )}

      {/* Edit Profile Modal */}
      {editProfileOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-xl">
            <div className="mb-4 flex items-center justify-between">
              <h3 className="text-lg font-bold text-slate-900">Edit Profile</h3>
              <button
                type="button"
                onClick={() => setEditProfileOpen(false)}
                className="text-sm text-slate-400 hover:text-slate-700"
              >
                ✕
              </button>
            </div>
            <form onSubmit={(e) => void handleSaveProfile(e)} className="space-y-3">
              <input
                required
                placeholder="Name"
                value={editForm.name}
                onChange={(e) => setEditForm({ ...editForm, name: e.target.value })}
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
              />
              <input
                placeholder="Delivery Address"
                value={editForm.address}
                onChange={(e) => setEditForm({ ...editForm, address: e.target.value })}
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm"
              />
              <div className="grid grid-cols-2 gap-2">
                <select
                  value={editForm.diet}
                  onChange={(e) => setEditForm({ ...editForm, diet: e.target.value as DietType })}
                  className="rounded-lg border border-slate-200 px-3 py-2 text-sm"
                >
                  <option value="veg">Veg</option>
                  <option value="jain">Jain</option>
                  <option value="eggetarian">Eggetarian</option>
                  <option value="nonveg">Non-Veg</option>
                </select>
                <select
                  value={editForm.city}
                  onChange={(e) => setEditForm({ ...editForm, city: e.target.value })}
                  className="rounded-lg border border-slate-200 px-3 py-2 text-sm"
                >
                  {DATASET_CITIES.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
                <input
                  placeholder="Allergens (comma-sep)"
                  value={editForm.allergens}
                  onChange={(e) => setEditForm({ ...editForm, allergens: e.target.value })}
                  className="rounded-lg border border-slate-200 px-3 py-2 text-sm"
                />
                <input
                  type="number"
                  placeholder="Budget (₹)"
                  value={editForm.budget}
                  onChange={(e) => setEditForm({ ...editForm, budget: e.target.value })}
                  className="rounded-lg border border-slate-200 px-3 py-2 text-sm"
                />
              </div>
              <button
                type="submit"
                className="w-full rounded-xl bg-[#FC8019] py-2.5 text-sm font-semibold text-white hover:bg-[#FF5A1F]"
              >
                Save Changes
              </button>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

export default App;
