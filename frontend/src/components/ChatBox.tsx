"use client";

import { useEffect, useRef, useState } from "react";
import {
  ChatMessage,
  confirmAgentAction,
  createChatSession,
  getSessionMessages,
  sendChatMessage,
} from "@/lib/api";
import { useAuth } from "@/context/AuthContext";

const QUICK_PROMPTS = [
  "Quels sont les tarifs des formations ?",
  "Orientez-moi selon mon profil",
  "Je veux me préinscrire",
  "Quels sont les créneaux d'entretien disponibles ?",
  "Je veux passer l'entretien interactif",
];

export default function ChatBox() {
  const { user, token, loading: authLoading } = useAuth();
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [confirmingToken, setConfirmingToken] = useState<string | null>(null);
  const [resolvedTokens, setResolvedTokens] = useState<Record<string, string>>({});
  const [mode, setMode] = useState<"agent" | "llm">("agent");
  const [useLlmRouter, setUseLlmRouter] = useState(false);
  const [error, setError] = useState("");
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (authLoading) return;
    let active = true;
    async function initSession() {
      try {
        const savedId = localStorage.getItem("smartcampus_session_id");
        if (savedId) {
          try {
            const history = await getSessionMessages(savedId, token || undefined);
            if (!active) return;
            setSessionId(savedId);
            setMessages(history);
            return;
          } catch {
            localStorage.removeItem("smartcampus_session_id");
          }
        }
        const newSession = await createChatSession();
        if (!active) return;
        localStorage.setItem("smartcampus_session_id", newSession.id);
        setSessionId(newSession.id);
      } catch {
        if (active) setError("Impossible de démarrer la session de chat.");
      }
    }
    void initSession();
    return () => {
      active = false;
    };
  }, [authLoading, token]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  async function dispatchMessage(text: string) {
    if (!text.trim() || !sessionId || sending) return;
    setSending(true);
    setError("");
    try {
      const { user_message, assistant_message } = await sendChatMessage(
        sessionId,
        text.trim(),
        token || undefined,
        { mode, useLlm: useLlmRouter },
      );
      setMessages((prev) => [...prev, user_message, assistant_message]);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Erreur lors de l'envoi du message.");
      setInput(text);
    } finally {
      setSending(false);
    }
  }

  async function handleSend(e: React.FormEvent) {
    e.preventDefault();
    if (!input.trim() || !sessionId || sending) return;
    const text = input.trim();
    setInput("");
    await dispatchMessage(text);
  }

  async function handleConfirm(confirmationToken: string, decision: "confirm" | "cancel") {
    if (!token) {
      setError("Connectez-vous avec un compte candidat pour confirmer cette action.");
      return;
    }
    setConfirmingToken(confirmationToken);
    setError("");
    try {
      const result = await confirmAgentAction(confirmationToken, decision, token);
      setResolvedTokens((prev) => ({ ...prev, [confirmationToken]: result.status }));
      setMessages((prev) => [
        ...prev,
        {
          id: -Date.now(),
          session_id: sessionId || "",
          sender: "assistant",
          content: result.message,
          created_at: new Date().toISOString(),
          confirmResult: result,
        },
      ]);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Impossible de confirmer l'action.");
    } finally {
      setConfirmingToken(null);
    }
  }

  async function handleNewSession() {
    localStorage.removeItem("smartcampus_session_id");
    setMessages([]);
    setResolvedTokens({});
    const newSession = await createChatSession();
    localStorage.setItem("smartcampus_session_id", newSession.id);
    setSessionId(newSession.id);
  }

  return (
    <section className="flex h-[620px] flex-col rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-3">
        <div>
          <h2 className="text-base font-bold text-[#042C53]">Assistant SmartCampus AI</h2>
          <p className="text-xs text-slate-500">
            {user ? `${user.full_name} (${user.role})` : "Mode visiteur"}
            {sessionId ? ` • Session ${sessionId.slice(0, 8)}` : ""}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className="inline-flex rounded-lg border border-slate-200 p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setMode("agent")}
              className={`rounded-md px-2 py-1 font-medium ${
                mode === "agent" ? "bg-[#185FA5] text-white" : "text-slate-600 hover:bg-slate-50"
              }`}
            >
              Agent
            </button>
            <button
              type="button"
              onClick={() => setMode("llm")}
              className={`rounded-md px-2 py-1 font-medium ${
                mode === "llm" ? "bg-[#0F6E56] text-white" : "text-slate-600 hover:bg-slate-50"
              }`}
            >
              Ollama LLM
            </button>
          </div>
          <button
            type="button"
            onClick={handleNewSession}
            className="rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-600 hover:bg-slate-50"
          >
            Nouvelle session
          </button>
        </div>
      </div>

      {mode === "agent" && (
        <div className="flex items-center justify-between border-b border-slate-100 bg-slate-50/70 px-4 py-1.5 text-[11px] text-slate-600">
          <span>Orientation, tarifs, préinscription, créneaux & entretien interactif</span>
          <label className="flex items-center gap-1.5 cursor-pointer">
            <input
              type="checkbox"
              checked={useLlmRouter}
              onChange={(e) => setUseLlmRouter(e.target.checked)}
              className="rounded border-slate-300"
            />
            Aide Ollama
          </label>
        </div>
      )}

      <div className="flex-1 overflow-y-auto p-4 space-y-3 bg-slate-50/50">
        {messages.length === 0 && (
          <div className="space-y-3">
            <div className="rounded-lg bg-[#E6F1FB] p-3 text-sm text-[#042C53]">
              Marhba ! Pose ta question sur les formations IIT ou ISB (en français, arabe ou derja), ou clique sur une action rapide :
            </div>
            <div className="flex flex-wrap gap-1.5">
              {QUICK_PROMPTS.map((q) => (
                <button
                  key={q}
                  type="button"
                  disabled={!sessionId || sending}
                  onClick={() => void dispatchMessage(q)}
                  className="rounded-full border border-[#185FA5]/30 bg-white px-2.5 py-1 text-xs text-[#185FA5] hover:bg-[#E6F1FB] disabled:opacity-50"
                >
                  {q}
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((msg) => {
          const meta = msg.agentMeta;
          const pending = meta?.pending_confirmation;
          const resolvedStatus = pending ? resolvedTokens[pending.confirmation_token] : undefined;

          return (
            <div
              key={msg.id}
              className={`flex flex-col ${msg.sender === "user" ? "items-end" : "items-start"}`}
            >
              <div
                className={`max-w-[88%] whitespace-pre-line rounded-2xl px-4 py-2.5 text-sm ${
                  msg.sender === "user"
                    ? "bg-[#185FA5] text-white"
                    : "bg-white text-slate-800 border border-slate-200"
                }`}
              >
                {msg.content}

                {meta && meta.citations.length > 0 && (
                  <div className="mt-2 border-t border-slate-100 pt-2 text-[11px] text-slate-500">
                    <span className="font-semibold text-slate-700">Sources : </span>
                    {meta.citations.map((c) => c.label).join(" · ")}
                  </div>
                )}

                {meta && meta.workflow_summary?.tool_name === "interactive_interview" && (
                  <div className="mt-2 rounded-lg bg-[#E6F1FB] px-3 py-1.5 text-xs text-[#042C53]">
                    Progression entretien :{" "}
                    <strong>
                      {String(meta.workflow_summary.answered_questions ?? 0)} /{" "}
                      {String(meta.workflow_summary.total_questions ?? 0)}
                    </strong>{" "}
                    réponse(s)
                  </div>
                )}

                {pending && (
                  <div className="mt-3 rounded-xl border border-[#185FA5]/30 bg-[#E6F1FB]/60 p-3 text-xs text-[#042C53]">
                    <p className="font-semibold">Confirmation requise ({pending.tool_name})</p>
                    {resolvedStatus ? (
                      <p className="mt-1 font-medium text-[#0F6E56]">
                        Statut : {resolvedStatus}
                      </p>
                    ) : (
                      <div className="mt-2 flex flex-wrap gap-2">
                        <button
                          type="button"
                          disabled={confirmingToken === pending.confirmation_token}
                          onClick={() => void handleConfirm(pending.confirmation_token, "confirm")}
                          className="rounded-lg bg-[#0F6E56] px-3 py-1.5 font-semibold text-white hover:bg-[#0a5542] disabled:opacity-50"
                        >
                          Confirmer
                        </button>
                        <button
                          type="button"
                          disabled={confirmingToken === pending.confirmation_token}
                          onClick={() => void handleConfirm(pending.confirmation_token, "cancel")}
                          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                        >
                          Annuler
                        </button>
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>
          );
        })}

        {sending && (
          <div className="flex justify-start">
            <div className="rounded-2xl border border-slate-200 bg-white px-4 py-2 text-xs text-slate-400">
              {mode === "llm" ? "Génération Ollama en cours..." : "Analyse en cours..."}
            </div>
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      {error && <p className="px-4 py-1 text-xs text-red-600">{error}</p>}

      <form onSubmit={handleSend} className="border-t border-slate-100 p-3 flex gap-2">
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder={
            mode === "llm"
              ? "Question libre au modèle local Ollama..."
              : "Écris ta question ou démarche..."
          }
          disabled={!sessionId || sending}
          className="flex-1 rounded-lg border border-slate-200 px-3 py-2 text-sm focus:border-[#185FA5] focus:outline-none disabled:bg-slate-50"
        />
        <button
          type="submit"
          disabled={!sessionId || sending || !input.trim()}
          className="rounded-lg bg-[#185FA5] px-4 py-2 text-sm font-medium text-white transition hover:bg-[#042C53] disabled:opacity-50"
        >
          Envoyer
        </button>
      </form>
    </section>
  );
}
