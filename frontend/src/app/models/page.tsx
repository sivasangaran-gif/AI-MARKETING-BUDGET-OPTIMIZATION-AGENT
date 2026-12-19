"use client";

import { useEffect, useState } from "react";
import { Activity } from "lucide-react";
import { apiFetch } from "@/lib/api";

export default function ModelsPage() {
  const [models, setModels] = useState<any[]>([]);
  const [health, setHealth] = useState<Record<string, any>>({});

  useEffect(() => {
    apiFetch<{ models: any[] }>("/api/models").then((d) => setModels(d.models)).catch(() => {});
  }, []);

  const check = async (provider: string) => {
    const res = await apiFetch(`/api/models/${provider}/health`, { method: "POST" });
    setHealth((prev) => ({ ...prev, [provider]: res }));
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-extrabold gradient-text">Model Management</h1>
        <p className="text-sm text-slate-600">Honest configuration & live health checks across all LLM providers.</p>
      </div>

      <div className="grid md:grid-cols-2 gap-4">
        {models.map((m) => {
          const h = health[m.provider];
          return (
            <div key={m.id} className="glass-card rounded-2xl p-5 space-y-3">
              <div className="flex items-center justify-between">
                <div>
                  <div className="font-bold text-slate-900 capitalize">{m.provider}</div>
                  <div className="text-xs font-mono text-slate-500">{m.model}</div>
                </div>
                <span className={`text-xs px-2.5 py-1 rounded-full font-semibold ${m.configured ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-700"}`}>
                  {m.configured ? "configured" : "not configured"}
                </span>
              </div>
              <p className="text-xs text-slate-600">{m.description}</p>
              {m.provider !== "deterministic" && (
                <button onClick={() => check(m.provider)} className="px-3 py-1.5 rounded-lg bg-blue-600 text-white text-xs font-semibold inline-flex items-center gap-1.5">
                  <Activity className="h-3.5 w-3.5" /> Check Health
                </button>
              )}
              {h && (
                <div className="text-xs bg-slate-50 p-2.5 rounded-lg border border-slate-200 font-mono">
                  status={h.status} {h.latency_ms ? `(${h.latency_ms} ms)` : ""} {h.message ? `— ${h.message}` : ""}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
