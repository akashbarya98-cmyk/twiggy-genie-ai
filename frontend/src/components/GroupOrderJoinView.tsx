import React, { useEffect, useState } from "react";
import { ArrowLeft, Plus, RefreshCw, ShoppingBag, Users } from "lucide-react";
import { addToGroupCart, getGroupCart, searchRestaurants, type RestaurantItem } from "../api";
import type { GroupCart } from "../types";

interface Props {
  groupId: string;
  token: string | null;
  onExit: () => void;
}

export const GroupOrderJoinView: React.FC<Props> = ({ groupId, token, onExit }) => {
  const [group, setGroup] = useState<GroupCart | null>(null);
  const [memberName, setMemberName] = useState("Riya");
  const [restaurants, setRestaurants] = useState<RestaurantItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [addingId, setAddingId] = useState<string | null>(null);

  const loadGroup = async () => {
    try {
      setError(null);
      const data = await getGroupCart(groupId);
      setGroup(data);
      if (token) {
        const rests = await searchRestaurants(token, { city: data.city });
        setRestaurants(
          data.restaurant_id ? rests.filter((r) => r.id === data.restaurant_id) : rests.slice(0, 6),
        );
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load group cart");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadGroup();
    const timer = window.setInterval(() => {
      void getGroupCart(groupId).then(setGroup).catch(() => undefined);
    }, 4000);
    return () => window.clearInterval(timer);
  }, [groupId, token]);

  const handleAdd = async (dishId: string) => {
    try {
      setAddingId(dishId);
      setError(null);
      const updated = await addToGroupCart(groupId, {
        member_name: memberName.trim() || "Friend",
        dish_id: dishId,
        quantity: 1,
      });
      setGroup(updated);
      await loadGroup();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add item");
    } finally {
      setAddingId(null);
    }
  };

  return (
    <div className="min-h-screen bg-slate-50 p-4 sm:p-8">
      <div className="mx-auto max-w-4xl space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex items-center gap-3">
            <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-orange-100 text-[#FC8019]">
              <Users className="h-6 w-6" />
            </div>
            <div>
              <h1 className="text-lg font-bold text-slate-900">Group Order • {groupId}</h1>
              <p className="text-xs text-slate-500">
                {group ? `${group.city}${group.restaurant_name ? ` • ${group.restaurant_name}` : " • Pick a restaurant"}` : "Loading..."}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => void loadGroup()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              <RefreshCw className="h-3.5 w-3.5" /> Refresh
            </button>
            <button
              type="button"
              onClick={onExit}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#FC8019] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#FF5A1F]"
            >
              <ArrowLeft className="h-3.5 w-3.5" /> Back to Genie
            </button>
          </div>
        </div>

        {error && (
          <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div>
        )}

        <div className="grid gap-6 md:grid-cols-3">
          <div className="space-y-4 md:col-span-2">
            <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
              <label className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-slate-500">
                Your Name
              </label>
              <input
                type="text"
                value={memberName}
                onChange={(e) => setMemberName(e.target.value)}
                placeholder="Enter your name"
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-[#FC8019] focus:outline-none"
              />
            </div>

            <div className="space-y-3">
              {loading && <div className="text-sm text-slate-500">Loading dishes...</div>}
              {!loading && restaurants.length === 0 && (
                <div className="rounded-2xl border border-slate-200 bg-white p-5 text-sm text-slate-600">
                  Sign in or pick a Demo Profile in Genie first to browse dishes, or add a known Dish ID below.
                </div>
              )}
              {restaurants.map((rest) => (
                <div key={rest.id} className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
                  <div className="mb-3 flex items-center justify-between">
                    <div>
                      <h3 className="font-semibold text-slate-900">{rest.name}</h3>
                      <p className="text-xs text-slate-500">
                        {rest.cuisine} • {rest.eta_minutes} mins
                      </p>
                    </div>
                  </div>
                  <div className="grid gap-2 sm:grid-cols-2">
                    {rest.dishes.slice(0, 6).map((dish) => (
                      <div
                        key={dish.id}
                        className="flex items-center justify-between rounded-xl border border-slate-100 bg-slate-50/70 p-2.5"
                      >
                        <div>
                          <div className="text-sm font-medium text-slate-800">{dish.name}</div>
                          <div className="text-xs text-slate-500">₹{dish.price} • ★ {dish.rating}</div>
                        </div>
                        <button
                          type="button"
                          disabled={addingId === dish.id}
                          onClick={() => void handleAdd(dish.id)}
                          className="inline-flex items-center gap-1 rounded-lg bg-orange-100 px-2.5 py-1 text-xs font-semibold text-[#FF5A1F] hover:bg-orange-200 disabled:opacity-50"
                        >
                          <Plus className="h-3.5 w-3.5" /> Add
                        </button>
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="mb-3 flex items-center gap-2 border-b border-slate-100 pb-3">
              <ShoppingBag className="h-4 w-4 text-[#FC8019]" />
              <h2 className="font-semibold text-slate-900">Group Cart</h2>
            </div>
            {!group || group.items.length === 0 ? (
              <p className="text-sm text-slate-500">No items added yet. Be the first!</p>
            ) : (
              <div className="space-y-3">
                {group.items.map((item, idx) => (
                  <div key={`${item.dish_id}-${idx}`} className="flex items-start justify-between text-sm">
                    <div>
                      <div className="font-medium text-slate-800">
                        {item.name} × {item.quantity}
                      </div>
                      <div className="text-xs text-[#FC8019]">Added by {item.member_name}</div>
                    </div>
                    <span className="font-medium text-slate-700">₹{item.line_total}</span>
                  </div>
                ))}
                <div className="border-t border-slate-100 pt-3 flex items-center justify-between font-bold text-slate-900">
                  <span>Subtotal</span>
                  <span>₹{group.subtotal}</span>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
