"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

export default function HistoryPage() {
  const [tasks, setTasks] = useState<any[]>([]);

  useEffect(() => {
    apiFetch<{ tasks: any[] }>("/api/tasks").then((d) => setTasks(d.tasks)).catch(() => {});
  }, []);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-extrabold gradient-text">Task History</h1>
        <p className="text-sm text-slate-600">Persisted autonomous runs, models used, durations, and verification states.</p>
      </div>
      <div className="glass-card rounded-2xl overflow-hidden">
        <table className="w-full text-sm text-left">
          <thead className="bg-slate-50 text-slate-600 text-xs uppercase">
            <tr>
              <th className="p-4">Prompt</th>
              <th className="p-4">Category</th>
              <th className="p-4">Model</th>
              <th className="p-4">Status</th>
              <th className="p-4">Duration</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {tasks.map((t) => (
              <tr key={t.id} className="hover:bg-white/70">
                <td className="p-4 font-medium text-slate-800 max-w-md truncate">{t.prompt}</td>
                <td className="p-4 text-slate-600">{t.category || "-"}</td>
                <td className="p-4 font-mono text-xs text-slate-600">{t.active_model || "-"}</td>
                <td className="p-4">
                  <span className={`px-2 py-0.5 rounded-full text-xs font-semibold ${t.status === "completed" ? "bg-emerald-50 text-emerald-700" : t.status === "failed" ? "bg-rose-50 text-rose-700" : "bg-blue-50 text-blue-700"}`}>
                    {t.status}
                  </span>
                </td>
                <td className="p-4 text-slate-600">{Math.round(t.duration_ms || 0)} ms</td>
              </tr>
            ))}
            {tasks.length === 0 && (
              <tr><td colSpan={5} className="p-6 text-center text-slate-500">No tasks recorded yet.</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
