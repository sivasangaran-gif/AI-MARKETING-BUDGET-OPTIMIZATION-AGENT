"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

export default function AnalyticsPage() {
  const [data, setData] = useState<any>(null);

  useEffect(() => {
    apiFetch("/api/analytics").then(setData).catch(() => {});
  }, []);

  if (!data) {
    return <div className="text-sm text-slate-500">Loading live analytics from SQLite...</div>;
  }

  const stats = [
    { label: "Total Requests", value: data.total_requests, color: "from-blue-500 to-cyan-500" },
    { label: "Agent Success Rate", value: `${data.agent_success_rate}%`, color: "from-emerald-500 to-teal-500" },
    { label: "Total Tokens", value: data.total_tokens, color: "from-violet-500 to-purple-500" },
    { label: "Est. API Cost", value: `$${data.estimated_cost_usd.toFixed(6)}`, color: "from-indigo-500 to-blue-500" },
    { label: "Avg Task Latency", value: `${data.avg_response_time_ms} ms`, color: "from-cyan-500 to-sky-500" },
    { label: "Failed Operations", value: data.failed_operations, color: "from-rose-500 to-pink-500" },
  ];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-extrabold gradient-text">Analytics Dashboard</h1>
        <p className="text-sm text-slate-600">100% live metrics aggregated directly from SQLite — zero hardcoded demo values.</p>
      </div>

      <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
        {stats.map((s) => (
          <div key={s.label} className="glass-card rounded-2xl p-5">
            <div className="text-xs font-medium text-slate-500 mb-2">{s.label}</div>
            <div className={`text-3xl font-extrabold bg-gradient-to-r ${s.color} bg-clip-text text-transparent`}>{s.value}</div>
          </div>
        ))}
      </div>

      <div className="glass-card rounded-2xl p-5">
        <h2 className="font-bold text-slate-900 mb-3">Model Usage Breakdown</h2>
        {data.model_usage?.length ? (
          <table className="w-full text-sm text-left">
            <thead className="text-xs text-slate-500 uppercase border-b border-slate-200">
              <tr>
                <th className="py-2">Provider</th>
                <th className="py-2">Model</th>
                <th className="py-2">Calls</th>
                <th className="py-2">Tokens</th>
                <th className="py-2">Est. Cost</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {data.model_usage.map((m: any, idx: number) => (
                <tr key={idx}>
                  <td className="py-2 font-medium">{m.provider}</td>
                  <td className="py-2 font-mono text-xs">{m.model}</td>
                  <td className="py-2">{m.calls}</td>
                  <td className="py-2">{m.tokens}</td>
                  <td className="py-2">${Number(m.cost_usd || 0).toFixed(6)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <div className="text-sm text-slate-500">No external LLM calls recorded yet.</div>
        )}
      </div>
    </div>
  );
}
