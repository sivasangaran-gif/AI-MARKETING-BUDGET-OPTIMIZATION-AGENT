"use client";

import { useState } from "react";
import { ExternalLink, Globe, ShieldAlert } from "lucide-react";
import { apiFetch } from "@/lib/api";

export default function ResearchPage() {
  const [query, setQuery] = useState("");
  const [urlsText, setUrlsText] = useState("");
  const [result, setResult] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const runResearch = async () => {
    setLoading(true);
    setError(null);
    try {
      const urls = urlsText.split("\n").map((u) => u.trim()).filter(Boolean);
      const data = await apiFetch("/api/research", {
        method: "POST",
        body: JSON.stringify({ query, urls }),
      });
      setResult(data);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-extrabold gradient-text">Web Research Workspace</h1>
        <p className="text-sm text-slate-600">Gemini Search grounding + SSRF-protected HTML extraction with authority ranking.</p>
      </div>

      <div className="glass-card rounded-2xl p-6 space-y-4">
        <input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Research query..."
          className="w-full bg-white border border-slate-200 rounded-xl px-4 py-2.5 text-sm"
        />
        <textarea
          value={urlsText}
          onChange={(e) => setUrlsText(e.target.value)}
          rows={3}
          placeholder="Optional public HTTPS URLs to fetch (one per line; private/local IPs are strictly blocked)"
          className="w-full bg-white border border-slate-200 rounded-xl px-4 py-2.5 text-sm"
        />
        <button
          onClick={runResearch}
          disabled={loading || !query.trim()}
          className="px-5 py-2.5 rounded-xl bg-gradient-to-r from-cyan-600 to-blue-600 text-white font-semibold text-sm inline-flex items-center gap-2 disabled:opacity-50"
        >
          <Globe className="h-4 w-4" /> {loading ? "Researching..." : "Run Research"}
        </button>
        {error && <div className="text-xs text-rose-700 bg-rose-50 p-3 rounded-xl border border-rose-200">{error}</div>}
      </div>

      {result && (
        <div className="space-y-4">
          {result.warnings?.map((w: string, i: number) => (
            <div key={i} className="flex items-start gap-2 p-3 rounded-xl bg-amber-50 border border-amber-200 text-amber-800 text-xs">
              <ShieldAlert className="h-4 w-4 shrink-0 mt-0.5" /> {w}
            </div>
          ))}
          <div className="glass-card rounded-2xl p-5 space-y-2">
            <h2 className="font-bold text-slate-900">Summary</h2>
            <p className="text-sm text-slate-700 whitespace-pre-wrap">{result.summary}</p>
          </div>
          <div className="grid md:grid-cols-2 gap-4">
            {result.sources?.map((s: any, i: number) => (
              <a key={i} href={s.url} target="_blank" rel="noreferrer" className="glass-card rounded-2xl p-4 hover:border-blue-300 transition space-y-1">
                <div className="flex items-center justify-between gap-2">
                  <div className="font-semibold text-sm text-blue-700 truncate">{s.title}</div>
                  <ExternalLink className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                </div>
                <div className="text-xs text-slate-500 truncate">{s.url}</div>
                <div className="text-xs text-emerald-700 font-medium">Authority: {s.authority_score} {s.published_date ? `• ${s.published_date}` : ""}</div>
              </a>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
