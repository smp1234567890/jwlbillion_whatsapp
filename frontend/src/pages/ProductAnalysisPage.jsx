import React, { useState, useEffect } from "react";
import { RefreshCw, ShoppingBag, Image as ImageIcon, MessageSquare } from "lucide-react";

const API_BASE = import.meta.env.VITE_API_URL || "https://api.jwlbillion.com";

export default function ProductAnalysisPage({ token, onOpenChat }) {
  const [days, setDays] = useState(30);
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState({ category_summary: [], missing_and_image_requests: [] });

  const fetchData = async (d = days) => {
    setLoading(true);
    try {
      const res = await fetch(`${API_BASE}/api/chat/product-analysis?days=${d}`, {
        headers: { Authorization: `Bearer ${token}` }
      });
      if (res.ok) {
        const json = await res.json();
        setData(json);
      }
    } catch (err) {
      console.error("Failed to fetch product analysis:", err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (token) fetchData(days);
  }, [token, days]);

  return (
    <div className="space-y-6">
      <div className="bg-white rounded-xl border border-slate-200 p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-lg font-semibold text-slate-900">Product Demand & Missing Stock Analysis</h2>
          <p className="text-sm text-slate-500">Unique customer requests by category & gender, plus customer-shared photos and uncarried items.</p>
        </div>
        <div className="flex items-center gap-2">
          {[7, 30, 90].map((d) => (
            <button
              key={d}
              onClick={() => setDays(d)}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium border ${
                days === d ? "bg-slate-900 text-white border-slate-900" : "bg-white text-slate-700 border-slate-200 hover:bg-slate-50"
              }`}
            >
              Last {d} Days
            </button>
          ))}
          <button
            onClick={() => fetchData(days)}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-emerald-600 text-white hover:bg-emerald-700 disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      {/* Category Demand Table */}
      <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-100 flex items-center gap-2">
          <ShoppingBag className="w-4 h-4 text-emerald-600" />
          <h3 className="font-semibold text-slate-900 text-sm">Category & Gender Demand (Unique Customers)</h3>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-sm text-left">
            <thead className="bg-slate-50 text-slate-600 text-xs uppercase">
              <tr>
                <th className="px-5 py-3">Category</th>
                <th className="px-5 py-3">Women's</th>
                <th className="px-5 py-3">Men's</th>
                <th className="px-5 py-3">Unspecified</th>
                <th className="px-5 py-3">Total Unique Customers</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {data.category_summary.map((row) => (
                <tr key={row.category} className="hover:bg-slate-50">
                  <td className="px-5 py-3 font-medium text-slate-900">{row.category}</td>
                  <td className="px-5 py-3 text-slate-700">{row.women_count}</td>
                  <td className="px-5 py-3 text-slate-700">{row.men_count}</td>
                  <td className="px-5 py-3 text-slate-500">{row.unspecified_count}</td>
                  <td className="px-5 py-3 font-semibold text-emerald-700">{row.unique_customers}</td>
                </tr>
              ))}
              {data.category_summary.length === 0 && (
                <tr>
                  <td colSpan={5} className="px-5 py-6 text-center text-slate-400">No category requests found in this range.</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Missing / Customer-Shared Photo Requests */}
      <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-100 flex items-center gap-2">
          <ImageIcon className="w-4 h-4 text-amber-600" />
          <h3 className="font-semibold text-slate-900 text-sm">Uncarried Items & Customer-Shared Product Photos</h3>
        </div>
        <div className="divide-y divide-slate-100">
          {data.missing_and_image_requests.map((item, idx) => (
            <div key={`${item.phone}-${idx}`} className="p-4 flex items-center justify-between gap-4 hover:bg-slate-50">
              <div className="flex items-center gap-4">
                {item.image_url ? (
                  <img
                    src={item.image_url}
                    alt="Customer request"
                    className="w-14 h-14 rounded-lg object-cover border border-slate-200"
                  />
                ) : (
                  <div className="w-14 h-14 rounded-lg bg-slate-100 flex items-center justify-center text-slate-400 text-xs">
                    No Image
                  </div>
                )}
                <div>
                  <div className="font-medium text-slate-900 text-sm">
                    {item.name} <span className="text-xs text-slate-500">({item.phone})</span>
                  </div>
                  <div className="text-xs text-slate-600 mt-0.5">
                    Categories: <span className="font-medium">{item.categories.join(", ")}</span> | Gender: <span className="font-medium">{item.gender}</span>
                    {item.unavailable_flagged && (
                      <span className="ml-2 px-2 py-0.5 rounded bg-amber-100 text-amber-800 font-medium">Not in Stock</span>
                    )}
                  </div>
                  {item.query && <div className="text-xs text-slate-500 mt-1">"{item.query}"</div>}
                </div>
              </div>
              <button
                onClick={() => onOpenChat && onOpenChat(item.phone)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium border border-slate-200 text-slate-700 hover:bg-slate-100"
              >
                <MessageSquare className="w-3.5 h-3.5" />
                Open Chat
              </button>
            </div>
          ))}
          {data.missing_and_image_requests.length === 0 && (
            <div className="p-6 text-center text-sm text-slate-400">No uncarried item or photo requests recorded in this range.</div>
          )}
        </div>
      </div>
    </div>
  );
}
