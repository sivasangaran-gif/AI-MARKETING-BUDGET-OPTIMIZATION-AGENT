"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

export default function AuthPage() {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [user, setUser] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiFetch("/api/auth/me").then((d) => setUser(d.user)).catch(() => {});
  }, []);

  const submit = async () => {
    setError(null);
    try {
      const endpoint = mode === "login" ? "/api/auth/login" : "/api/auth/register";
      const body = mode === "login" ? { email, password } : { email, display_name: displayName, password };
      const res = await apiFetch(endpoint, { method: "POST", body: JSON.stringify(body) });
      window.localStorage.setItem("superweb_token", res.token);
      setUser(res.user);
      setPassword("");
    } catch (e: any) {
      setError(e.message);
    }
  };

  const logout = async () => {
    await apiFetch("/api/auth/logout", { method: "POST" });
    window.localStorage.removeItem("superweb_token");
    setUser(null);
  };

  return (
    <div className="max-w-md mx-auto space-y-6 py-8">
      <div className="text-center">
        <h1 className="text-3xl font-extrabold gradient-text">Account Access</h1>
        <p className="text-sm text-slate-600">Salted scrypt password hashing & session tokens.</p>
      </div>

      {user ? (
        <div className="glass-card rounded-2xl p-6 space-y-4 text-center">
          <div className="font-bold text-slate-900">{user.display_name}</div>
          <div className="text-sm text-slate-500">{user.email}</div>
          <button onClick={logout} className="w-full py-2.5 rounded-xl bg-slate-900 text-white text-sm font-semibold">
            Sign Out
          </button>
        </div>
      ) : (
        <div className="glass-card rounded-2xl p-6 space-y-4">
          <div className="flex rounded-xl bg-slate-100 p-1 text-xs font-semibold">
            <button onClick={() => setMode("login")} className={`flex-1 py-2 rounded-lg ${mode === "login" ? "bg-white shadow text-blue-600" : "text-slate-600"}`}>Sign In</button>
            <button onClick={() => setMode("register")} className={`flex-1 py-2 rounded-lg ${mode === "register" ? "bg-white shadow text-blue-600" : "text-slate-600"}`}>Register</button>
          </div>
          {mode === "register" && (
            <input value={displayName} onChange={(e) => setDisplayName(e.target.value)} placeholder="Display name" className="w-full bg-white border border-slate-200 rounded-xl px-4 py-2.5 text-sm" />
          )}
          <input value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Email address" className="w-full bg-white border border-slate-200 rounded-xl px-4 py-2.5 text-sm" />
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Password (min 8 chars)" className="w-full bg-white border border-slate-200 rounded-xl px-4 py-2.5 text-sm" />
          {error && <div className="text-xs text-rose-700 bg-rose-50 border border-rose-200 p-3 rounded-xl">{error}</div>}
          <button onClick={submit} className="w-full py-2.5 rounded-xl bg-gradient-to-r from-blue-600 to-violet-600 text-white text-sm font-semibold">
            {mode === "login" ? "Sign In" : "Create Account"}
          </button>
        </div>
      )}
    </div>
  );
}
