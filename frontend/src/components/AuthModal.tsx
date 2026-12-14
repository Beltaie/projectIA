"use client";

import { useState } from "react";
import { linkSessionToUser, registerUser } from "@/lib/api";
import { useAuth } from "@/context/AuthContext";

interface AuthModalProps {
  onClose: () => void;
}

export default function AuthModal({ onClose }: AuthModalProps) {
  const { login } = useAuth();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [consentLink, setConsentLink] = useState(true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError("");

    try {
      if (mode === "register") {
        await registerUser({ email, password, full_name: fullName });
      }

      const { token } = await login(email, password);

      const sessionId = localStorage.getItem("smartcampus_session_id");
      if (sessionId && consentLink) {
        await linkSessionToUser(sessionId, token);
      }

      onClose();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Une erreur est survenue");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
      <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-xl">
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-lg font-bold text-[#042C53]">
            {mode === "login" ? "Connexion" : "Créer un compte"}
          </h2>
          <button
            onClick={onClose}
            className="text-sm text-slate-400 hover:text-slate-600"
          >
            ✕
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          {mode === "register" && (
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">
                Nom complet
              </label>
              <input
                type="text"
                required
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Ex: Ahmed Ben Ali"
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-[#185FA5] focus:outline-none"
              />
            </div>
          )}

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">
              Email
            </label>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="candidat@iit.tn"
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-[#185FA5] focus:outline-none"
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">
              Mot de passe
            </label>
            <input
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="••••••••"
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-[#185FA5] focus:outline-none"
            />
          </div>

          <label className="flex items-center gap-2 text-xs text-slate-700">
            <input
              type="checkbox"
              checked={consentLink}
              onChange={(e) => setConsentLink(e.target.checked)}
              className="rounded border-slate-300"
            />
            Associer ma conversation actuelle à mon compte
          </label>

          {error && (
            <p className="rounded-lg bg-red-50 p-2.5 text-xs text-red-600">{error}</p>
          )}

          <button
            type="submit"
            disabled={loading}
            className="w-full rounded-lg bg-[#185FA5] py-2.5 text-sm font-medium text-white transition hover:bg-[#042C53] disabled:opacity-50"
          >
            {loading
              ? "Chargement..."
              : mode === "login"
              ? "Se connecter"
              : "S'inscrire"}
          </button>
        </form>

        <div className="mt-4 text-center text-xs text-slate-500">
          {mode === "login" ? (
            <>
              Pas encore de compte ?{" "}
              <button
                onClick={() => {
                  setMode("register");
                  setError("");
                }}
                className="font-semibold text-[#185FA5] hover:underline"
              >
                S&apos;inscrire
              </button>
            </>
          ) : (
            <>
              Déjà inscrit ?{" "}
              <button
                onClick={() => {
                  setMode("login");
                  setError("");
                }}
                className="font-semibold text-[#185FA5] hover:underline"
              >
                Se connecter
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}