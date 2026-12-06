"use client";

import Link from "next/link";
import { useState } from "react";
import AuthModal from "@/components/AuthModal";
import { useAuth } from "@/context/AuthContext";

const ADMIN_ROLES = ["admin", "direction", "responsable_iit", "responsable_isb"];

export default function SiteHeader() {
  const { user, logout, loading } = useAuth();
  const [showAuthModal, setShowAuthModal] = useState(false);

  return (
    <>
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-6 py-4">
          <Link href="/" className="flex items-center gap-2">
            <span className="h-3 w-3 rounded-full bg-[#0F6E56]" />
            <span className="text-lg font-bold text-[#042C53]">SmartCampus AI</span>
          </Link>

          <nav aria-label="Navigation principale" className="flex flex-wrap items-center gap-4 text-sm">
            <Link href="/" className="font-medium text-slate-700 hover:text-[#185FA5]">
              Accueil
            </Link>
            <Link href="/qcm" className="font-medium text-slate-700 hover:text-[#185FA5]">
              Orientation QCM
            </Link>
            {user?.role === "candidat" && (
              <Link href="/candidat" className="font-medium text-slate-700 hover:text-[#185FA5]">
                Mon espace
              </Link>
            )}
            {user && ADMIN_ROLES.includes(user.role) && (
              <Link href="/admin" className="font-medium text-slate-700 hover:text-[#185FA5]">
                Administration
              </Link>
            )}
          </nav>

          <div className="flex items-center gap-3">
            {user ? (
              <>
                <span className="hidden rounded-full bg-[#E1F5EE] px-3 py-1 text-xs font-semibold text-[#0F6E56] sm:inline">
                  {user.full_name} ({user.role})
                </span>
                <button
                  type="button"
                  onClick={logout}
                  className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-50"
                >
                  Déconnexion
                </button>
              </>
            ) : (
              <button
                type="button"
                disabled={loading}
                onClick={() => setShowAuthModal(true)}
                className="rounded-lg bg-[#185FA5] px-4 py-1.5 text-xs font-medium text-white transition hover:bg-[#042C53] disabled:opacity-50"
              >
                Connexion / Inscription
              </button>
            )}
          </div>
        </div>
      </header>
      {showAuthModal && <AuthModal onClose={() => setShowAuthModal(false)} />}
    </>
  );
}
