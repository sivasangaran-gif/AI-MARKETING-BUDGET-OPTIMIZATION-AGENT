"use client";

import Link from "next/link";
import { ArrowRight, Bot, Brain, Cpu, Globe, Plug, ShieldCheck, Workflow } from "lucide-react";

const CARDS = [
  { title: "Multi-LLM Intelligence", desc: "Gemini, OpenAI, Ollama & OpenAI-compatible routing with honest health checks and automatic fallback.", href: "/models", icon: Cpu, grad: "from-blue-500 to-cyan-500" },
  { title: "Autonomous Agent Control", desc: "10 specialized agents coordinated with bounded loops, SSE streaming, cancellation, and verification.", href: "/agents", icon: Bot, grad: "from-violet-500 to-purple-500" },
  { title: "Grounded Web Research", desc: "Gemini Google Search grounding plus SSRF-protected URL extraction with ranked citations.", href: "/research", icon: Globe, grad: "from-cyan-500 to-emerald-500" },
  { title: "Universal API Registry", desc: "Register REST connectors with server-side secret masking, latency tracking, and SSRF validation.", href: "/apis", icon: Plug, grad: "from-emerald-500 to-teal-500" },
  { title: "TF-IDF Vector Memory", desc: "Persistent short-term & long-term memory with similarity retrieval, inspection, editing, and deletion.", href: "/memory", icon: Brain, grad: "from-indigo-500 to-violet-500" },
  { title: "Workflow Approval Gates", desc: "Multi-step workflows requiring explicit user approval before executing external operations.", href: "/workflows", icon: Workflow, grad: "from-blue-600 to-indigo-600" },
];

export default function LandingPage() {
  return (
    <div className="space-y-8">
      <section className="glass-card rounded-3xl p-8 md:p-12 relative overflow-hidden">
        <div className="absolute -top-24 -right-24 h-72 w-72 rounded-full bg-gradient-to-br from-blue-400/25 via-violet-400/25 to-cyan-400/25 blur-3xl pointer-events-none" />
        <div className="relative max-w-3xl space-y-5">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-blue-50 border border-blue-200 text-blue-700 text-xs font-semibold">
            <ShieldCheck className="h-3.5 w-3.5" />
            Deterministic Financial Guardrails + Multi-Agent Orchestration
          </div>
          <h1 className="text-4xl md:text-5xl font-extrabold tracking-tight leading-tight">
            Meet <span className="gradient-text">SUPER WEB</span>, your autonomous AI command platform.
          </h1>
          <p className="text-slate-600 text-lg leading-relaxed">
            Combine multi-LLM reasoning, SSRF-safe web research, API connectors, persistent memory, document intelligence, live SSE agent control, and the deterministic Marketing Budget Optimization Agent in one unified workspace.
          </p>
          <div className="flex flex-wrap gap-3 pt-2">
            <Link href="/chat" className="inline-flex items-center gap-2 px-6 py-3 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 text-white font-semibold shadow-lg shadow-blue-500/25 hover:opacity-95 transition">
              Launch AI Chat <ArrowRight className="h-4 w-4" />
            </Link>
            <Link href="/agents" className="inline-flex items-center gap-2 px-6 py-3 rounded-xl bg-white border border-slate-200 text-slate-800 font-semibold hover:bg-slate-50 transition">
              Open Control Center
            </Link>
            <Link href="/settings" className="inline-flex items-center gap-2 px-6 py-3 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 font-semibold hover:bg-emerald-100 transition">
              Marketing Optimizer Bridge
            </Link>
          </div>
        </div>
      </section>

      <section className="grid md:grid-cols-2 lg:grid-cols-3 gap-5">
        {CARDS.map((card) => {
          const Icon = card.icon;
          return (
            <Link key={card.href} href={card.href} className="glass-card rounded-2xl p-6 hover:-translate-y-1 transition-all group">
              <div className={`h-11 w-11 rounded-xl bg-gradient-to-br ${card.grad} text-white flex items-center justify-center mb-4 shadow-md`}>
                <Icon className="h-5 w-5" />
              </div>
              <h2 className="font-bold text-slate-900 text-lg mb-1.5 group-hover:text-blue-600 transition">{card.title}</h2>
              <p className="text-sm text-slate-600 leading-relaxed">{card.desc}</p>
            </Link>
          );
        })}
      </section>
    </div>
  );
}
