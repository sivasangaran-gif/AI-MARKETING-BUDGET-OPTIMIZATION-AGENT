"use client";

import { useEffect, useState } from "react";
import { Plus, Search, Trash2 } from "lucide-react";
import { apiFetch } from "@/lib/api";

export default function MemoryPage() {
  const [memories, setMemories] = useState<any[]>([]);
  const [query, setQuery] = useState("");
  const [content, setContent] = useState("");
  const [tags, setTags] = useState("");

  const load = (q?: string) => {
    const path = q ? `/api/memories?q=${encodeURIComponent(q)}` : "/api/memories";
    apiFetch<{ memories: any[] }>(path).then((d) => setMemories(d.memories)).catch(() => {});
  };

  useEffect(() => { load(); }, []);

  const add = async () => {
    if (!content.trim()) return;
    await apiFetch("/api/memories", {
      method: "POST",
      body: JSON.stringify({
        content,
        scope: "project",
        category: "knowledge",
        tags: tags.split(",").map((t) => t.trim()).filter(Boolean),
      }),
    });
    setContent(""); setTags("");
    load(query);
  };

  const del = async (id: string) => {
    await apiFetch(`/api/memories/${id}`, { method: "DELETE" });
    load(query);
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-extrabold gradient-text">Memory Management</h1>
        <p className="text-sm text-slate-600">SQLite persistence with TF-IDF cosine similarity retrieval.</p>
      </div>

      <div className="glass-card rounded-2xl p-5 space-y-3">
        <textarea value={content} onChange={(e) => setContent(e.target.value)} rows={2} placeholder="Save approved project knowledge or preference..." className="w-full bg-white border border-slate-200 rounded-xl px-4 py-2.5 text-sm" />
        <div className="flex flex-wrap gap-3">
          <input value={tags} onChange={(e) => setTags(e.target.value)} placeholder="Tags (comma-separated)" className="flex-1 bg-white border border-slate-200 rounded-xl px-3 py-2 text-sm" />
          <button onClick={add} className="px-4 py-2 rounded-xl bg-gradient-to-r from-violet-600 to-blue-600 text-white text-sm font-semibold inline-flex items-center gap-1.5">
            <Plus className="h-4 w-4" /> Save Memory
          </button>
        </div>
      </div>

      <div className="flex gap-2">
        <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Semantic similarity search..." className="flex-1 bg-white border border-slate-200 rounded-xl px-4 py-2 text-sm" />
        <button onClick={() => load(query)} className="px-4 py-2 rounded-xl bg-white border border-slate-200 text-sm font-semibold inline-flex items-center gap-1.5">
          <Search className="h-4 w-4" /> Search
        </button>
      </div>

      <div className="space-y-3">
        {memories.map((m) => (
          <div key={m.id} className="glass-card rounded-2xl p-4 flex items-start justify-between gap-4">
            <div className="space-y-1">
              <div className="text-sm text-slate-800">{m.content}</div>
              <div className="flex flex-wrap gap-1.5 text-[11px]">
                <span className="px-2 py-0.5 rounded-full bg-violet-50 text-violet-700">{m.scope}</span>
                {m.similarity_score !== undefined && (
                  <span className="px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700">score={m.similarity_score}</span>
                )}
                {m.tags?.map((t: string) => (
                  <span key={t} className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-600">#{t}</span>
                ))}
              </div>
            </div>
            <button onClick={() => del(m.id)} className="text-slate-400 hover:text-rose-600"><Trash2 className="h-4 w-4" /></button>
          </div>
        ))}
        {memories.length === 0 && <div className="text-sm text-slate-500">No stored memories yet.</div>}
      </div>
    </div>
  );
}
