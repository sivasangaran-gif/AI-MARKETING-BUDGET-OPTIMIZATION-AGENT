"use client";

import { useEffect, useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { apiFetch } from "@/lib/api";

export default function ApisPage() {
  const [connectors, setConnectors] = useState<any[]>([]);
  const [name, setName] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [authType, setAuthType] = useState("none");
  const [authEnv, setAuthEnv] = useState("");
  const [error, setError] = useState<string | null>(null);

  const load = () => {
    apiFetch<{ connectors: any[] }>("/api/connectors").then((d) => setConnectors(d.connectors)).catch((e) => setError(e.message));
  };

  useEffect(() => { load(); }, []);

  const add = async () => {
    setError(null);
    try {
      await apiFetch("/api/connectors", {
        method: "POST",
        body: JSON.stringify({ name, base_url: baseUrl, auth_type: authType, auth_env_var: authEnv || null }),
      });
      setName(""); setBaseUrl(""); setAuthEnv("");
      load();
    } catch (e: any) {
      setError(e.message);
    }
  };

  const del = async (id: string) => {
    await apiFetch(`/api/connectors/${id}`, { method: "DELETE" });
    load();
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-extrabold gradient-text">API Integration Dashboard</h1>
        <p className="text-sm text-slate-600">Server-side credential masking, SSRF validation, request metrics, and health status.</p>
      </div>

      <div className="glass-card rounded-2xl p-5 grid md:grid-cols-5 gap-3">
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Connector name" className="bg-white border border-slate-200 rounded-xl px-3 py-2 text-sm" />
        <input value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} placeholder="https://api.example.com" className="md:col-span-2 bg-white border border-slate-200 rounded-xl px-3 py-2 text-sm" />
        <select value={authType} onChange={(e) => setAuthType(e.target.value)} className="bg-white border border-slate-200 rounded-xl px-3 py-2 text-sm">
          <option value="none">No Auth</option>
          <option value="bearer">Bearer Token</option>
          <option value="api_key">API Key</option>
        </select>
        <button onClick={add} className="rounded-xl bg-gradient-to-r from-emerald-600 to-cyan-600 text-white font-semibold text-sm inline-flex items-center justify-center gap-1.5 py-2">
          <Plus className="h-4 w-4" /> Register
        </button>
        {authType !== "none" && (
          <input value={authEnv} onChange={(e) => setAuthEnv(e.target.value)} placeholder="Env var name (e.g. MY_API_TOKEN)" className="md:col-span-3 bg-white border border-slate-200 rounded-xl px-3 py-2 text-sm" />
        )}
      </div>
      {error && <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs">{error}</div>}

      <div className="grid md:grid-cols-2 gap-4">
        {connectors.map((c) => (
          <div key={c.id} className="glass-card rounded-2xl p-5 space-y-2">
            <div className="flex items-center justify-between">
              <div className="font-bold text-slate-900">{c.name}</div>
              <button onClick={() => del(c.id)} className="text-slate-400 hover:text-rose-600"><Trash2 className="h-4 w-4" /></button>
            </div>
            <div className="text-xs text-slate-500">{c.base_url}</div>
            <div className="flex flex-wrap gap-2 text-xs pt-1">
              <span className="px-2 py-0.5 rounded-full bg-blue-50 text-blue-700">{c.health_status}</span>
              <span className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-700">Reqs: {c.request_count}</span>
              <span className="px-2 py-0.5 rounded-full bg-rose-50 text-rose-700">Errs: {c.error_count}</span>
              <span className="px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700">{c.avg_latency_ms} ms</span>
            </div>
          </div>
        ))}
        {connectors.length === 0 && <div className="text-sm text-slate-500">No external API connectors registered yet.</div>}
      </div>
    </div>
  );
}
