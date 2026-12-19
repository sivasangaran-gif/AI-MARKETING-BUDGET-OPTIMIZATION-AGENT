"use client";

import { useEffect, useRef, useState } from "react";
import {
  CheckCircle2,
  Clock,
  Database,
  FileCode2,
  Globe,
  Play,
  Square,
  Terminal,
  Wrench,
  XCircle,
} from "lucide-react";
import { API_BASE, apiFetch } from "@/lib/api";

export default function AgentControlPage() {
  const [prompt, setPrompt] = useState("");
  const [tools, setTools] = useState<any[]>([]);
  const [taskId, setTaskId] = useState<string | null>(null);
  const [status, setStatus] = useState("idle");
  const [activeAgent, setActiveAgent] = useState<string | null>(null);
  const [steps, setSteps] = useState<{ agent: string; status: string }[]>([]);
  const [events, setEvents] = useState<any[]>([]);
  const [detail, setDetail] = useState<any>(null);
  const [previewFile, setPreviewFile] = useState<{ path: string; content: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const esRef = useRef<EventSource | null>(null);

  const loadTools = () => {
    apiFetch<{ tools: any[] }>("/api/tools")
      .then((d) => setTools(d.tools))
      .catch((e) => setError(e.message));
  };

  useEffect(() => {
    loadTools();
  }, []);

  const launch = async (overridePrompt?: string) => {
    const text = (overridePrompt ?? prompt).trim();
    if (!text) return;
    if (overridePrompt) setPrompt(overridePrompt);
    setEvents([]);
    setSteps([]);
    setDetail(null);
    setPreviewFile(null);
    setError(null);
    setStatus("queued");
    try {
      const created = await apiFetch<{ task_id: string }>("/api/tasks", {
        method: "POST",
        body: JSON.stringify({ prompt: text }),
      });
      setTaskId(created.task_id);
      esRef.current?.close();
      const es = new EventSource(`${API_BASE}/api/tasks/${created.task_id}/stream`);
      esRef.current = es;
      es.onmessage = async (ev) => {
        const payload = JSON.parse(ev.data);
        setEvents((prev) => [payload, ...prev]);
        if (payload.tools) setTools(payload.tools);
        if (payload.agent) setActiveAgent(payload.agent);
        if (payload.steps) setSteps(payload.steps);
        if (payload.type === "completed" || payload.type === "failed" || payload.type === "cancelled") {
          setStatus(payload.type);
          const full = await apiFetch(`/api/tasks/${created.task_id}`);
          setDetail(full);
          loadTools();
          es.close();
        } else {
          setStatus("running");
        }
      };
      es.onerror = () => es.close();
    } catch (e: any) {
      setError(e.message);
      setStatus("failed");
    }
  };

  const openFile = async (project: string, path: string) => {
    try {
      const d = await apiFetch<{ path: string; content: string }>(
        `/api/workspace/${encodeURIComponent(project)}/file?path=${encodeURIComponent(path)}`
      );
      setPreviewFile(d);
    } catch (e: any) {
      setError(e.message);
    }
  };

  const stop = async () => {
    if (!taskId) return;
    await apiFetch(`/api/tasks/${taskId}/cancel`, { method: "POST" });
    setStatus("cancelled");
    esRef.current?.close();
  };

  const artifacts = detail?.task?.artifacts || {};
  const filesChanged: any[] = artifacts.files_changed || [];
  const testResults: any[] = artifacts.test_results || [];
  const apiResponses: any[] = artifacts.api_responses || [];
  const dbReport = artifacts.db_report;
  const lastTest = testResults.length > 0 ? testResults[testResults.length - 1] : null;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-extrabold gradient-text">Live Agent Control Center</h1>
        <p className="text-sm text-slate-600">
          Real tool discovery, autonomous coding with sandboxed pytest, API calls, database inspection, and live SSE streaming.
        </p>
      </div>

      {/* Live Tool Discovery Panel */}
      <div className="glass-card rounded-2xl p-5 space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="font-bold text-slate-900 inline-flex items-center gap-2 text-sm">
            <Wrench className="h-4 w-4 text-blue-600" />
            Registered Tools ({tools.filter((t) => t.available).length}/{tools.length} available)
          </h2>
          <button onClick={loadTools} className="text-xs text-blue-600 font-semibold hover:underline">
            Refresh
          </button>
        </div>
        <div className="grid sm:grid-cols-2 lg:grid-cols-5 gap-2">
          {tools.map((t) => (
            <div
              key={t.name}
              title={`${t.description}\n${t.status_detail}`}
              className={`p-2.5 rounded-xl border text-xs ${
                t.available
                  ? "bg-emerald-50/70 border-emerald-200 text-emerald-900"
                  : "bg-amber-50/70 border-amber-200 text-amber-900"
              }`}
            >
              <div className="font-mono font-bold truncate">{t.name}</div>
              <div className="text-[10px] opacity-80 truncate">{t.available ? "AVAILABLE" : "UNAVAILABLE"}</div>
            </div>
          ))}
        </div>
      </div>

      {/* Command Input */}
      <div className="glass-card rounded-2xl p-5 space-y-3">
        <div className="flex gap-3">
          <input
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && launch()}
            placeholder="e.g. Create a small Python calculator project with pytest tests and run them"
            className="flex-1 bg-white border border-slate-200 rounded-xl px-4 py-2.5 text-sm"
          />
          {status === "running" || status === "queued" ? (
            <button onClick={stop} className="px-5 py-2.5 rounded-xl bg-rose-600 text-white font-semibold text-sm inline-flex items-center gap-2">
              <Square className="h-4 w-4" /> Cancel
            </button>
          ) : (
            <button onClick={() => launch()} className="px-5 py-2.5 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 text-white font-semibold text-sm inline-flex items-center gap-2">
              <Play className="h-4 w-4" /> Execute
            </button>
          )}
        </div>
        <div className="flex flex-wrap gap-2 text-xs">
          <button
            onClick={() => launch("Create a small Python calculator project with add, subtract, multiply, divide, and pytest unit tests, then run pytest.")}
            className="px-3 py-1 rounded-full bg-blue-50 text-blue-700 border border-blue-200 hover:bg-blue-100"
          >
            Demo: Build & Test Python Calculator
          </button>
          <button
            onClick={() => launch("Inspect the SQLite database schema and report all available tables and registered API connectors.")}
            className="px-3 py-1 rounded-full bg-violet-50 text-violet-700 border border-violet-200 hover:bg-violet-100"
          >
            Demo: Inspect DB Schema & API Registry
          </button>
        </div>
        {error && <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs">{error}</div>}
      </div>

      {/* Plan & SSE */}
      <div className="grid lg:grid-cols-2 gap-5">
        <div className="glass-card rounded-2xl p-5 space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="font-bold text-slate-900">Execution Plan</h2>
            <span className="text-xs px-2.5 py-1 rounded-full bg-blue-50 text-blue-700 font-semibold uppercase">{status}</span>
          </div>
          {activeAgent && <div className="text-xs text-violet-700 font-medium">Active Agent: {activeAgent}</div>}
          <div className="space-y-2">
            {steps.map((s, i) => (
              <div key={i} className="flex items-center justify-between p-3 rounded-xl bg-white border border-slate-200 text-sm">
                <span className="font-medium text-slate-800">{s.agent}</span>
                {s.status === "completed" ? (
                  <CheckCircle2 className="h-4 w-4 text-emerald-500" />
                ) : s.status === "running" ? (
                  <Clock className="h-4 w-4 text-blue-500 animate-spin" />
                ) : (
                  <XCircle className="h-4 w-4 text-slate-300" />
                )}
              </div>
            ))}
            {steps.length === 0 && <div className="text-sm text-slate-400">Launch a task to inspect its live multi-agent plan.</div>}
          </div>
        </div>

        <div className="glass-card rounded-2xl p-5 space-y-3">
          <h2 className="font-bold text-slate-900">SSE Event Stream</h2>
          <div className="max-h-72 overflow-y-auto space-y-2 text-xs font-mono">
            {events.map((ev, i) => (
              <div key={i} className="p-2.5 rounded-lg bg-slate-900 text-cyan-200">
                [{ev.type}] {ev.agent || ""} {ev.model || ""} {ev.project_name || ""} {ev.available_count !== undefined ? `tools=${ev.available_count}` : ""} {ev.duration_ms ? `(${ev.duration_ms} ms)` : ""}
              </div>
            ))}
            {events.length === 0 && <div className="text-slate-400 font-sans text-sm">No events yet.</div>}
          </div>
        </div>
      </div>

      {/* Real Execution Artifacts */}
      {detail && (
        <div className="space-y-5">
          {filesChanged.length > 0 && (
            <div className="glass-card rounded-2xl p-5 space-y-3">
              <h2 className="font-bold text-slate-900 inline-flex items-center gap-2">
                <FileCode2 className="h-4 w-4 text-indigo-600" />
                Files Changed in <span className="font-mono text-sm">{artifacts.project_dir}</span>
              </h2>
              <div className="flex flex-wrap gap-2">
                {filesChanged.map((f, i) => (
                  <button
                    key={i}
                    onClick={() => openFile(artifacts.project_name, f.path)}
                    className="px-3 py-1.5 rounded-lg bg-white border border-indigo-200 text-xs font-mono hover:bg-indigo-50"
                  >
                    <span className="font-bold text-indigo-700">{f.action}</span> {f.path} ({f.size_bytes} B)
                  </button>
                ))}
              </div>
              {previewFile && (
                <div className="space-y-1">
                  <div className="text-xs font-mono font-semibold text-slate-600">{previewFile.path}</div>
                  <pre className="p-4 rounded-xl bg-slate-900 text-emerald-200 text-xs overflow-x-auto max-h-80">
                    {previewFile.content}
                  </pre>
                </div>
              )}
            </div>
          )}

          {lastTest && (
            <div className="glass-card rounded-2xl p-5 space-y-2">
              <div className="flex items-center justify-between">
                <h2 className="font-bold text-slate-900 inline-flex items-center gap-2">
                  <Terminal className="h-4 w-4 text-cyan-600" />
                  Actual Test Results ({lastTest.command})
                </h2>
                <span className={`text-xs px-2.5 py-1 rounded-full font-bold ${lastTest.passed ? "bg-emerald-100 text-emerald-700" : "bg-rose-100 text-rose-700"}`}>
                  {lastTest.passed ? "PASSED" : "FAILED"} (exit {lastTest.exit_code}, {lastTest.duration_ms} ms)
                </span>
              </div>
              <pre className="p-4 rounded-xl bg-slate-900 text-cyan-100 text-xs overflow-x-auto max-h-72">
                {lastTest.stdout || lastTest.stderr || "(no output)"}
              </pre>
            </div>
          )}

          {apiResponses.length > 0 && (
            <div className="glass-card rounded-2xl p-5 space-y-2">
              <h2 className="font-bold text-slate-900 inline-flex items-center gap-2">
                <Globe className="h-4 w-4 text-emerald-600" /> API Calls
              </h2>
              <pre className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs overflow-x-auto">
                {JSON.stringify(apiResponses, null, 2)}
              </pre>
            </div>
          )}

          {dbReport && (
            <div className="glass-card rounded-2xl p-5 space-y-2">
              <h2 className="font-bold text-slate-900 inline-flex items-center gap-2">
                <Database className="h-4 w-4 text-violet-600" /> Database Inspection ({dbReport.schema.table_count} tables)
              </h2>
              <div className="flex flex-wrap gap-2 text-xs font-mono">
                {dbReport.schema.tables.map((t: any) => (
                  <span key={t.table} className="px-2.5 py-1 rounded-lg bg-violet-50 border border-violet-200 text-violet-800">
                    {t.table} ({t.row_count})
                  </span>
                ))}
              </div>
            </div>
          )}

          <div className="glass-card rounded-2xl p-5 space-y-3">
            <h2 className="font-bold text-slate-900">Agent Report & Verification</h2>
            <div className="text-sm whitespace-pre-wrap bg-white p-4 rounded-xl border border-slate-200">
              {detail.task.result_text}
            </div>
            <div className="text-xs text-slate-600">
              Model: <strong>{detail.task.active_model}</strong> | Duration: <strong>{detail.task.duration_ms} ms</strong> | Tool calls: <strong>{detail.tool_executions.length}</strong> | Verification: <strong>{detail.task.verification?.passed ? "PASSED" : "WARNINGS/FAILED"}</strong>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
