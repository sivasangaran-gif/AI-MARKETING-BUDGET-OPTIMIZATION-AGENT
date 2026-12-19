"use client";

import { useEffect, useState } from "react";
import { ShieldCheck } from "lucide-react";
import { apiFetch } from "@/lib/api";

export default function SettingsPage() {
  const [health, setHealth] = useState<any>(null);
  const [optResult, setOptResult] = useState<any>(null);

  useEffect(() => {
    apiFetch("/api/health").then(setHealth).catch(() => {});
  }, []);

  const runOptimizer = async () => {
    const res = await apiFetch("/api/marketing/run", { method: "POST" });
    setOptResult(res);
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-extrabold gradient-text">Settings & Marketing Optimizer Bridge</h1>
        <p className="text-sm text-slate-600">Environment status and deterministic Marketing Budget Optimization Agent bridge.</p>
      </div>

      <div className="glass-card rounded-2xl p-6 space-y-3">
        <h2 className="font-bold text-slate-900">Provider Configuration Status</h2>
        {health ? (
          <div className="grid sm:grid-cols-2 gap-3 text-sm">
            <div className="p-3 rounded-xl bg-white border border-slate-200">Gemini configured: <strong>{String(health.providers.gemini_configured)}</strong></div>
            <div className="p-3 rounded-xl bg-white border border-slate-200">OpenAI configured: <strong>{String(health.providers.openai_configured)}</strong></div>
            <div className="p-3 rounded-xl bg-white border border-slate-200">Ollama host: <strong className="font-mono text-xs">{health.providers.ollama_host}</strong></div>
            <div className="p-3 rounded-xl bg-white border border-slate-200">OpenAI-compatible: <strong>{String(health.providers.openai_compat_configured)}</strong></div>
          </div>
        ) : (
          <div className="text-sm text-slate-500">Backend unreachable. Start FastAPI on port 8000.</div>
        )}
      </div>

      <div className="glass-card rounded-2xl p-6 space-y-4">
        <div className="flex items-center gap-2 text-emerald-700 font-semibold text-sm">
          <ShieldCheck className="h-4 w-4" /> Deterministic Optimizer Remains Sole Financial Authority
        </div>
        <p className="text-sm text-slate-600">
          Runs the preserved `code/` Marketing Budget Optimization Agent directly. LLMs can never alter budget allocations or fabricate missing evidence.
        </p>
        <button onClick={runOptimizer} className="px-5 py-2.5 rounded-xl bg-gradient-to-r from-emerald-600 to-teal-600 text-white text-sm font-semibold">
          Run Marketing Optimizer Bridge
        </button>
        {optResult && (
          <pre className="p-4 rounded-xl bg-slate-900 text-emerald-200 text-xs overflow-x-auto">
            {JSON.stringify(optResult, null, 2)}
          </pre>
        )}
      </div>
    </div>
  );
}
