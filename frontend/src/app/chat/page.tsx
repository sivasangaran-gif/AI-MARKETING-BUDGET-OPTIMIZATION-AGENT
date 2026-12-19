"use client";

import { useEffect, useRef, useState } from "react";
import { Copy, ExternalLink, Paperclip, RotateCcw, Send, Square } from "lucide-react";
import { API_BASE, apiFetch } from "@/lib/api";

type ModelInfo = { id: string; provider: string; model: string; configured: boolean };
type Message = { id: string; role: string; content: string; model_used?: string; citations?: any[]; tool_calls?: any[] };

export default function ChatPage() {
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [selectedModel, setSelectedModel] = useState<string>("");
  const [conversations, setConversations] = useState<any[]>([]);
  const [activeConv, setActiveConv] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [prompt, setPrompt] = useState("");
  const [uploadedFile, setUploadedFile] = useState<{ file_id: string; filename: string } | null>(null);
  const [activeTask, setActiveTask] = useState<string | null>(null);
  const [liveAgent, setLiveAgent] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const esRef = useRef<EventSource | null>(null);

  useEffect(() => {
    apiFetch<{ models: ModelInfo[] }>("/api/models")
      .then((d) => {
        setModels(d.models);
        if (d.models.length > 0) setSelectedModel(d.models[0].id);
      })
      .catch((e) => setError(e.message));
    loadConvs();
  }, []);

  const loadConvs = () => {
    apiFetch<{ conversations: any[] }>("/api/conversations")
      .then((d) => setConversations(d.conversations))
      .catch(() => {});
  };

  const openConv = async (id: string) => {
    setActiveConv(id);
    const d = await apiFetch<{ messages: Message[] }>(`/api/conversations/${id}/messages`);
    setMessages(d.messages);
  };

  const handleUpload = async (file: File) => {
    setError(null);
    const fd = new FormData();
    fd.append("file", file);
    try {
      const res = await apiFetch("/api/files/upload", { method: "POST", body: fd });
      setUploadedFile({ file_id: res.file_id, filename: res.filename });
    } catch (e: any) {
      setError(e.message);
    }
  };

  const runPrompt = async (text: string) => {
    if (!text.trim()) return;
    setError(null);
    setMessages((prev) => [...prev, { id: `tmp-${Date.now()}`, role: "user", content: text }]);
    setPrompt("");
    try {
      const created = await apiFetch<{ task_id: string; conversation_id: string }>("/api/tasks", {
        method: "POST",
        body: JSON.stringify({
          prompt: text,
          preferred_model: selectedModel || undefined,
          conversation_id: activeConv || undefined,
          attached_file_id: uploadedFile?.file_id || undefined,
        }),
      });
      setActiveConv(created.conversation_id);
      setActiveTask(created.task_id);
      setLiveAgent("PlannerAgent");
      setUploadedFile(null);
      loadConvs();

      esRef.current?.close();
      const es = new EventSource(`${API_BASE}/api/tasks/${created.task_id}/stream`);
      esRef.current = es;
      es.onmessage = (ev) => {
        const data = JSON.parse(ev.data);
        if (data.agent) setLiveAgent(data.agent);
        if (data.type === "completed") {
          const arts = data.artifacts || {};
          const summaryBits: string[] = [];
          if (arts.files_changed?.length) {
            summaryBits.push(`Files changed: ${arts.files_changed.length} (${arts.project_dir})`);
          }
          if (arts.test_results?.length) {
            const lt = arts.test_results[arts.test_results.length - 1];
            summaryBits.push(`pytest: ${lt.passed ? "PASS" : "FAIL"} (exit ${lt.exit_code})`);
          }
          setMessages((prev) => [
            ...prev,
            {
              id: `asst-${Date.now()}`,
              role: "assistant",
              content: data.result_text || "",
              model_used: data.model,
              citations: data.citations || [],
              tool_calls: summaryBits,
            },
          ]);
          setActiveTask(null);
          setLiveAgent(null);
          es.close();
        } else if (data.type === "failed" || data.type === "cancelled") {
          setError(data.error || data.message || "Task stopped.");
          setActiveTask(null);
          setLiveAgent(null);
          es.close();
        }
      };
      es.onerror = () => es.close();
    } catch (e: any) {
      setError(e.message);
    }
  };

  const cancelTask = async () => {
    if (!activeTask) return;
    await apiFetch(`/api/tasks/${activeTask}/cancel`, { method: "POST" });
    esRef.current?.close();
    setActiveTask(null);
    setLiveAgent(null);
  };

  const lastUser = [...messages].reverse().find((m) => m.role === "user")?.content;

  return (
    <div className="grid lg:grid-cols-[240px_1fr] gap-5 h-[calc(100vh-5rem)]">
      <div className="glass-card rounded-2xl p-4 flex flex-col gap-3 overflow-y-auto">
        <button
          onClick={() => {
            setActiveConv(null);
            setMessages([]);
          }}
          className="w-full py-2 px-3 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 text-white text-sm font-semibold"
        >
          + New Conversation
        </button>
        <div className="text-xs font-semibold text-slate-500 uppercase tracking-wider mt-1">History</div>
        <div className="space-y-1">
          {conversations.map((c) => (
            <button
              key={c.id}
              onClick={() => openConv(c.id)}
              className={`w-full text-left px-3 py-2 rounded-lg text-xs truncate ${
                activeConv === c.id ? "bg-blue-50 text-blue-700 font-semibold" : "text-slate-600 hover:bg-slate-100"
              }`}
            >
              {c.title}
            </button>
          ))}
          {conversations.length === 0 && <div className="text-xs text-slate-400 px-2">No conversations yet.</div>}
        </div>
      </div>

      <div className="glass-card rounded-2xl flex flex-col overflow-hidden">
        <div className="p-4 border-b border-slate-200/70 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="font-bold text-slate-900">AI Chat Workspace</h1>
            <p className="text-xs text-slate-500">Multi-agent orchestration with live SSE status & citations</p>
          </div>
          <select
            value={selectedModel}
            onChange={(e) => setSelectedModel(e.target.value)}
            className="text-xs bg-white border border-slate-200 rounded-lg px-3 py-2 font-medium"
          >
            {models.map((m) => (
              <option key={m.id} value={m.id}>
                {m.provider}: {m.model} {m.configured ? "" : "(not configured)"}
              </option>
            ))}
          </select>
        </div>

        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          {messages.length === 0 && (
            <div className="text-center text-slate-500 py-16 space-y-2">
              <div className="text-lg font-semibold gradient-text">Ask SUPER WEB anything</div>
              <p className="text-sm">Try: &ldquo;Optimize my marketing budget using the HackerRank dataset&rdquo; or paste a public URL to analyze.</p>
            </div>
          )}
          {messages.map((m) => (
            <div key={m.id} className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}>
              <div
                className={`max-w-[82%] rounded-2xl p-4 text-sm whitespace-pre-wrap ${
                  m.role === "user"
                    ? "bg-gradient-to-r from-blue-600 to-violet-600 text-white"
                    : "bg-white border border-slate-200 text-slate-800 shadow-sm"
                }`}
              >
                {m.content}
                {m.role === "assistant" && (
                  <div className="mt-3 pt-2 border-t border-slate-100 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
                    <span>{m.model_used || "assistant"}</span>
                    <div className="flex gap-2">
                      <button onClick={() => navigator.clipboard.writeText(m.content)} className="inline-flex items-center gap-1 hover:text-blue-600">
                        <Copy className="h-3 w-3" /> Copy
                      </button>
                      {lastUser && (
                        <button onClick={() => runPrompt(lastUser)} className="inline-flex items-center gap-1 hover:text-violet-600">
                          <RotateCcw className="h-3 w-3" /> Regenerate
                        </button>
                      )}
                    </div>
                  </div>
                )}
                {m.citations && m.citations.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {m.citations.map((c, idx) => (
                      <a
                        key={idx}
                        href={c.url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-cyan-50 text-cyan-700 border border-cyan-200 text-[11px]"
                      >
                        <ExternalLink className="h-3 w-3" /> {c.title || c.url}
                      </a>
                    ))}
                  </div>
                )}
              </div>
            </div>
          ))}
          {liveAgent && (
            <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full bg-violet-50 border border-violet-200 text-violet-700 text-xs font-medium">
              <span className="h-2 w-2 rounded-full bg-violet-500 animate-pulse" />
              Active agent: {liveAgent}
            </div>
          )}
          {error && <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs">{error}</div>}
        </div>

        <div className="p-4 border-t border-slate-200/70 space-y-2">
          {uploadedFile && (
            <div className="text-xs text-emerald-700 bg-emerald-50 border border-emerald-200 px-3 py-1 rounded-lg inline-block">
              Attached: {uploadedFile.filename}
            </div>
          )}
          <div className="flex gap-2">
            <label className="p-2.5 rounded-xl bg-slate-100 hover:bg-slate-200 cursor-pointer text-slate-600">
              <Paperclip className="h-4 w-4" />
              <input
                type="file"
                className="hidden"
                onChange={(e) => e.target.files?.[0] && handleUpload(e.target.files[0])}
              />
            </label>
            <input
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && !e.shiftKey && runPrompt(prompt)}
              placeholder="Ask an agent to research, analyze a CSV, review code, or run the marketing optimizer..."
              className="flex-1 bg-white border border-slate-200 rounded-xl px-4 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500/40"
            />
            {activeTask ? (
              <button onClick={cancelTask} className="px-4 py-2.5 rounded-xl bg-rose-600 text-white text-sm font-semibold inline-flex items-center gap-1.5">
                <Square className="h-4 w-4" /> Stop
              </button>
            ) : (
              <button onClick={() => runPrompt(prompt)} className="px-4 py-2.5 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 text-white text-sm font-semibold inline-flex items-center gap-1.5">
                <Send className="h-4 w-4" /> Send
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
