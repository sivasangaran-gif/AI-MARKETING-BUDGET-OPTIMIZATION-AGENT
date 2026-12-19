"use client";

import { useEffect, useState } from "react";
import { Play, Plus, ShieldCheck, Trash2 } from "lucide-react";
import { apiFetch } from "@/lib/api";

export default function WorkflowsPage() {
  const [workflows, setWorkflows] = useState<any[]>([]);
  const [executions, setExecutions] = useState<any[]>([]);
  const [name, setName] = useState("");
  const [requiresApproval, setRequiresApproval] = useState(true);
  const [feedback, setFeedback] = useState<string | null>(null);

  const load = () => {
    apiFetch<{ workflows: any[]; executions: any[] }>("/api/workflows")
      .then((d) => {
        setWorkflows(d.workflows);
        setExecutions(d.executions);
      })
      .catch(() => {});
  };

  useEffect(() => { load(); }, []);

  const create = async () => {
    if (!name.trim()) return;
    await apiFetch("/api/workflows", {
      method: "POST",
      body: JSON.stringify({
        name,
        requires_approval: requiresApproval,
        steps: [
          { agent: "PlannerAgent", action: "plan_scope" },
          { agent: "ResearchAgent", action: "gather_evidence" },
          { agent: "VerificationAgent", action: "verify_outputs" },
        ],
      }),
    });
    setName("");
    load();
  };

  const execute = async (id: string, approved: boolean) => {
    const res = await apiFetch(`/api/workflows/${id}/execute`, {
      method: "POST",
      body: JSON.stringify({ approved }),
    });
    setFeedback(`Workflow execution status: ${res.status}`);
    load();
  };

  const del = async (id: string) => {
    await apiFetch(`/api/workflows/${id}`, { method: "DELETE" });
    load();
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-extrabold gradient-text">Workflow Builder</h1>
        <p className="text-sm text-slate-600">Sequential multi-agent workflows protected by explicit user approval gates.</p>
      </div>

      <div className="glass-card rounded-2xl p-5 flex flex-wrap items-center gap-3">
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Workflow name" className="flex-1 bg-white border border-slate-200 rounded-xl px-4 py-2 text-sm" />
        <label className="text-xs font-medium text-slate-700 inline-flex items-center gap-2">
          <input type="checkbox" checked={requiresApproval} onChange={(e) => setRequiresApproval(e.target.checked)} />
          Require explicit approval
        </label>
        <button onClick={create} className="px-4 py-2 rounded-xl bg-gradient-to-r from-blue-600 to-indigo-600 text-white text-sm font-semibold inline-flex items-center gap-1.5">
          <Plus className="h-4 w-4" /> Create Workflow
        </button>
      </div>

      {feedback && <div className="p-3 rounded-xl bg-blue-50 border border-blue-200 text-blue-700 text-xs">{feedback}</div>}

      <div className="grid md:grid-cols-2 gap-4">
        {workflows.map((wf) => (
          <div key={wf.id} className="glass-card rounded-2xl p-5 space-y-3">
            <div className="flex items-center justify-between">
              <div className="font-bold text-slate-900">{wf.name}</div>
              <button onClick={() => del(wf.id)} className="text-slate-400 hover:text-rose-600"><Trash2 className="h-4 w-4" /></button>
            </div>
            <div className="text-xs text-slate-500">Steps: {wf.steps?.length || 0} • Approval gate: {wf.requires_approval ? "ON" : "OFF"}</div>
            <div className="flex gap-2">
              <button onClick={() => execute(wf.id, false)} className="px-3 py-1.5 rounded-lg bg-white border border-slate-200 text-xs font-semibold inline-flex items-center gap-1">
                <Play className="h-3.5 w-3.5" /> Run (Unapproved)
              </button>
              <button onClick={() => execute(wf.id, true)} className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-semibold inline-flex items-center gap-1">
                <ShieldCheck className="h-3.5 w-3.5" /> Approve & Run
              </button>
            </div>
          </div>
        ))}
        {workflows.length === 0 && <div className="text-sm text-slate-500">No workflows created yet.</div>}
      </div>

      {executions.length > 0 && (
        <div className="glass-card rounded-2xl p-5 space-y-2">
          <h2 className="font-bold text-slate-900 text-sm">Recent Executions</h2>
          {executions.slice(0, 6).map((ex) => (
            <div key={ex.id} className="text-xs flex justify-between p-2 rounded-lg bg-white border border-slate-100">
              <span className="font-mono">{ex.workflow_id.slice(0, 8)}</span>
              <span className="font-semibold text-blue-700">{ex.status}</span>
              <span className="text-slate-500">{ex.duration_ms} ms</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
