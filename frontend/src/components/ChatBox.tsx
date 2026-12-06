"use client";

import { useEffect, useRef, useState } from "react";
import {
  ChatMessage,
  createChatSession,
  getSessionMessages,
  sendChatMessage,
} from "@/lib/api";
import { useAuth } from "@/context/AuthContext";

export default function ChatBox() {
  const { token, loading: authLoading } = useAuth();
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (authLoading) return;
    async function initSession() {
      try {
        const savedId = localStorage.getItem("smartcampus_session_id");
        if (savedId) {
          try {
            const history = await getSessionMessages(savedId, token || undefined);
            setSessionId(savedId);
            setMessages(history);
            return;
          } catch {
            localStorage.removeItem("smartcampus_session_id");
          }
        }
        const newSession = await createChatSession();
        localStorage.setItem("smartcampus_session_id", newSession.id);
        setSessionId(newSession.id);
      } catch {
        setError("Impossible de démarrer la session de chat.");
      }
    }
    initSession();
  }, [authLoading, token]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  async function handleSend(e: React.FormEvent) {
    e.preventDefault();
    if (!input.trim() || !sessionId || sending) return;

    const text = input.trim();
    setInput("");
    setSending(true);
    setError("");

    try {
      const { user_message, assistant_message } = await sendChatMessage(
        sessionId,
        text,
        token || undefined,
      );
      setMessages((prev) => [...prev, user_message, assistant_message]);
    } catch {
      setError("Erreur lors de l'envoi du message.");
      setInput(text);
    } finally {
      setSending(false);
    }
  }

  async function handleNewSession() {
    localStorage.removeItem("smartcampus_session_id");
    setMessages([]);
    const newSession = await createChatSession();
    localStorage.setItem("smartcampus_session_id", newSession.id);
    setSessionId(newSession.id);
  }

  return (
    <section className="flex h-[540px] flex-col rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
        <div>
          <h2 className="text-base font-bold text-[#042C53]">Assistant SmartCampus AI</h2>
          <p className="text-xs text-slate-500">
            Mode visiteur actif {sessionId ? `• Session ${sessionId.slice(0, 8)}` : ""}
          </p>
        </div>
        <button
          onClick={handleNewSession}
          className="rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-600 hover:bg-slate-50"
        >
          Nouvelle session
        </button>
      </div>

      <div className="flex-1 overflow-y-auto p-4 space-y-3 bg-slate-50/50">
        {messages.length === 0 && (
          <div className="rounded-lg bg-[#E6F1FB] p-3 text-sm text-[#042C53]">
            Marhba ! Pose ta question sur les formations IIT ou ISB (en français, arabe ou derja).
          </div>
        )}

        {messages.map((msg) => (
          <div
            key={msg.id}
            className={`flex ${msg.sender === "user" ? "justify-end" : "justify-start"}`}
          >
            <div
              className={`max-w-[82%] rounded-2xl px-4 py-2.5 text-sm ${
                msg.sender === "user"
                  ? "bg-[#185FA5] text-white"
                  : "bg-white text-slate-800 border border-slate-200"
              }`}
            >
              {msg.content}
            </div>
          </div>
        ))}

        {error && <p className="text-xs text-red-600">{error}</p>}
        <div ref={bottomRef} />
      </div>

      <form onSubmit={handleSend} className="flex gap-2 border-t border-slate-100 p-3">
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Écris ton message..."
          disabled={!sessionId || sending}
          className="flex-1 rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-900 focus:border-[#185FA5] focus:outline-none"
        />
        <button
          type="submit"
          disabled={!sessionId || sending || !input.trim()}
          className="rounded-lg bg-[#185FA5] px-4 py-2 text-sm font-medium text-white transition hover:bg-[#042C53] disabled:opacity-50"
        >
          {sending ? "..." : "Envoyer"}
        </button>
      </form>
    </section>
  );
}