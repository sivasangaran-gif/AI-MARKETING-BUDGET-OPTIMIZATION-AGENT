"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { motion } from "framer-motion";
import {
  Activity,
  BarChart3,
  Bot,
  Brain,
  Cpu,
  Globe,
  History,
  LogIn,
  MessageSquare,
  Plug,
  Settings,
  Sparkles,
  Workflow,
} from "lucide-react";

const NAV_ITEMS = [
  { href: "/", label: "Overview", icon: Sparkles },
  { href: "/chat", label: "AI Chat", icon: MessageSquare },
  { href: "/agents", label: "Agent Control", icon: Bot },
  { href: "/research", label: "Web Research", icon: Globe },
  { href: "/apis", label: "API Registry", icon: Plug },
  { href: "/models", label: "Models", icon: Cpu },
  { href: "/memory", label: "Memory", icon: Brain },
  { href: "/history", label: "Task History", icon: History },
  { href: "/workflows", label: "Workflows", icon: Workflow },
  { href: "/analytics", label: "Analytics", icon: BarChart3 },
  { href: "/settings", label: "Settings", icon: Settings },
  { href: "/auth", label: "Account", icon: LogIn },
];

export default function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  return (
    <div className="flex min-h-screen">
      <aside className="hidden lg:flex w-64 flex-col p-4 glass-card border-r border-slate-200/70 sticky top-0 h-screen">
        <Link href="/" className="flex items-center gap-3 px-2 py-3 mb-4">
          <div className="h-10 w-10 rounded-2xl bg-gradient-to-br from-blue-600 via-violet-600 to-cyan-500 flex items-center justify-center text-white shadow-lg">
            <Activity className="h-5 w-5" />
          </div>
          <div>
            <div className="font-bold text-slate-900 tracking-tight">SUPER WEB</div>
            <div className="text-[11px] font-medium text-slate-500">Autonomous AI Platform</div>
          </div>
        </Link>

        <nav className="flex-1 space-y-1 overflow-y-auto">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = pathname === item.href;
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`flex items-center gap-3 px-3 py-2.5 rounded-xl text-sm font-medium transition-all ${
                  active
                    ? "bg-gradient-to-r from-blue-600 to-violet-600 text-white shadow-md shadow-blue-500/20"
                    : "text-slate-600 hover:bg-white/80 hover:text-slate-900"
                }`}
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>

        <div className="mt-4 p-3 rounded-xl bg-gradient-to-br from-emerald-50 to-cyan-50 border border-emerald-200/70 text-xs text-slate-700">
          <div className="font-semibold text-emerald-700 mb-0.5">Safety Active</div>
          SSRF guard, approval gates, and deterministic optimizer authority enforced.
        </div>
      </aside>

      <div className="flex-1 flex flex-col min-w-0">
        <header className="lg:hidden glass-card px-4 py-3 flex items-center gap-2 overflow-x-auto border-b border-slate-200/70">
          {NAV_ITEMS.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium whitespace-nowrap ${
                pathname === item.href ? "bg-blue-600 text-white" : "text-slate-600 bg-white/70"
              }`}
            >
              {item.label}
            </Link>
          ))}
        </header>

        <motion.main
          key={pathname}
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.2 }}
          className="flex-1 p-5 md:p-8 max-w-7xl w-full mx-auto"
        >
          {children}
        </motion.main>
      </div>
    </div>
  );
}
