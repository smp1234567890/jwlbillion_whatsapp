import React, { useState, useEffect } from "react";
import { RefreshCw, Clock, MessageSquare, CheckCircle2, Search } from "lucide-react";
import api from "../api";

export default function CustomerWaitingPage({ onOpenChat }) {
  const [loading, setLoading] = useState(false);
  const [items, setItems] = useState([]);
  const [search, setSearch] = useState("");
  const [resolvingKey, setResolvingKey] = useState("");

  const fetchWaiting = async () => {
    setLoading(true);
    try {
      const res = await api.get("/api/chat/waiting-for");
      setItems(res.data?.items || []);
    } catch (err) {
      console.error("Failed to fetch waiting customers:", err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchWaiting();
  }, []);

  const handleResolve = async (phone, item) => {
    const key = `${phone}::${item}`;
    setResolvingKey(key);
    try {
      await api.post("/api/chat/waiting-for/resolve", { phone, item });
      setItems((prev) => prev.filter((x) => !(x.phone === phone && x.item === item)));
    } catch (err) {
      console.error("Failed to resolve waiting item:", err);
    } finally {
      setResolvingKey("");
    }
  };

  const filtered = items.filter((row) => {
    if (!search.trim()) return true;
    const q = search.toLowerCase();
    return (
      (row.name || "").toLowerCase().includes(q) ||
      (row.phone || "").toLowerCase().includes(q) ||
      (row.item || "").toLowerCase().includes(q)
    );
  });

  return (
    <div className="space-y-6">
      <div className="bg-white rounded-xl border border-slate-200 p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">Customer Waiting For</h2>
          <p className="text-sm text-slate-500">
            Customers waiting for out-of-stock or restock items — click Open Chat to notify them when back in stock.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <div className="relative">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search name, phone, item..."
              className="pl-9 pr-3 py-1.5 text-xs border border-slate-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-emerald-500/30"
            />
          </div>
          <button
            onClick={fetchWaiting}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-emerald-600 text-white hover:bg-emerald-700 disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-100 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Clock className="w-4 h-4 text-amber-600" />
            <h3 className="font-semibold text-slate-900 text-sm">
              Waiting List ({filtered.length})
            </h3>
          </div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm text-left">
            <thead className="bg-slate-50 text-slate-600 text-xs uppercase">
              <tr>
                <th className="px-5 py-3">Customer Name</th>
                <th className="px-5 py-3">Phone Number</th>
                <th className="px-5 py-3">Item Waiting For</th>
                <th className="px-5 py-3">Requested</th>
                <th className="px-5 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {filtered.map((row) => {
                const key = `${row.phone}::${row.item}`;
                return (
                  <tr key={key} className="hover:bg-slate-50">
                    <td className="px-5 py-3 font-medium text-slate-900">{row.name || "Customer"}</td>
                    <td className="px-5 py-3 text-slate-700 font-mono text-xs">{row.phone}</td>
                    <td className="px-5 py-3 text-slate-800 font-medium">{row.item}</td>
                    <td className="px-5 py-3 text-slate-500 text-xs">
                      {row.requested_at ? new Date(row.requested_at).toLocaleString() : "—"}
                    </td>
                    <td className="px-5 py-3 text-right">
                      <div className="inline-flex items-center gap-2">
                        {onOpenChat && (
                          <button
                            onClick={() => onOpenChat(row.phone)}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-medium bg-emerald-50 text-emerald-700 hover:bg-emerald-100"
                          >
                            <MessageSquare className="w-3.5 h-3.5" />
                            Open Chat
                          </button>
                        )}
                        <button
                          onClick={() => handleResolve(row.phone, row.item)}
                          disabled={resolvingKey === key}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-medium bg-slate-100 text-slate-700 hover:bg-slate-200 disabled:opacity-50"
                        >
                          <CheckCircle2 className="w-3.5 h-3.5" />
                          Notified
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
              {filtered.length === 0 && (
                <tr>
                  <td colSpan={5} className="px-5 py-8 text-center text-slate-400">
                    {loading ? "Loading waiting list..." : "No customers waiting for restock."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
