"use client";

import { FormEvent, useEffect, useState } from "react";
import SiteHeader from "@/components/SiteHeader";
import { useAuth } from "@/context/AuthContext";
import {
  Application,
  ApplicationType,
  createApplication,
  getMyApplications,
  getMyInterviews,
  getPrograms,
  Interview,
  Program,
} from "@/lib/api";

export default function CandidatePage() {
  const { user, token, loading: authLoading } = useAuth();
  const [programs, setPrograms] = useState<Program[]>([]);
  const [applications, setApplications] = useState<Application[]>([]);
  const [interviews, setInterviews] = useState<Interview[]>([]);
  const [programId, setProgramId] = useState("");
  const [applicationType, setApplicationType] = useState<ApplicationType>("preinscription");
  const [bacSection, setBacSection] = useState("");
  const [bacAverage, setBacAverage] = useState("");
  const [notes, setNotes] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  useEffect(() => {
    if (!token || user?.role !== "candidat") return;
    let active = true;
    Promise.all([getPrograms(), getMyApplications(token), getMyInterviews(token)])
      .then(([availablePrograms, ownApplications, ownInterviews]) => {
        if (!active) return;
        setPrograms(availablePrograms);
        setApplications(ownApplications);
        setInterviews(ownInterviews);
        if (availablePrograms.length > 0) setProgramId(String(availablePrograms[0].id));
      })
      .catch((loadError: unknown) => {
        if (active) {
          setError(loadError instanceof Error ? loadError.message : "Erreur de chargement.");
        }
      });
    return () => {
      active = false;
    };
  }, [token, user?.role]);

  async function refreshOwnData() {
    if (!token) return;
    const [ownApplications, ownInterviews] = await Promise.all([
      getMyApplications(token),
      getMyInterviews(token),
    ]);
    setApplications(ownApplications);
    setInterviews(ownInterviews);
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!token || !programId) return;
    setLoading(true);
    setError("");
    setSuccess("");
    try {
      await createApplication(token, {
        program_id: Number(programId),
        application_type: applicationType,
        bac_section: bacSection || undefined,
        bac_average: bacAverage ? Number(bacAverage) : undefined,
        notes: notes || undefined,
      });
      await refreshOwnData();
      setNotes("");
      setSuccess("Votre demande a bien été envoyée.");
    } catch (submitError: unknown) {
      setError(submitError instanceof Error ? submitError.message : "Impossible de soumettre la demande.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen bg-[#F8FAFC] text-slate-900">
      <SiteHeader />
      <main className="mx-auto max-w-6xl space-y-8 px-6 py-10">
        <div>
          <p className="text-sm font-semibold text-[#0F6E56]">Espace candidat</p>
          <h1 className="mt-1 text-3xl font-bold text-[#042C53]">Mes démarches</h1>
        </div>

        {authLoading ? (
          <p className="text-sm text-slate-600">Chargement du compte...</p>
        ) : user?.role !== "candidat" ? (
          <p className="rounded-xl border border-slate-200 bg-white p-5 text-sm text-slate-700">
            Connectez-vous avec un compte candidat pour accéder à cet espace.
          </p>
        ) : (
          <>
            <form onSubmit={handleSubmit} className="grid gap-4 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm md:grid-cols-2">
              <h2 className="text-xl font-bold text-[#042C53] md:col-span-2">Nouvelle préinscription ou équivalence</h2>
              <label className="space-y-1 text-sm font-medium text-slate-700">
                Type de demande
                <select
                  value={applicationType}
                  onChange={(event) => setApplicationType(event.target.value as ApplicationType)}
                  className="w-full rounded-lg border border-slate-200 px-3 py-2"
                >
                  <option value="preinscription">Préinscription</option>
                  <option value="equivalence">Demande d&apos;équivalence</option>
                </select>
              </label>
              <label className="space-y-1 text-sm font-medium text-slate-700">
                Formation
                <select
                  required
                  value={programId}
                  onChange={(event) => setProgramId(event.target.value)}
                  className="w-full rounded-lg border border-slate-200 px-3 py-2"
                >
                  {programs.map((program) => (
                    <option key={program.id} value={program.id}>{program.school} · {program.name}</option>
                  ))}
                </select>
              </label>
              <label className="space-y-1 text-sm font-medium text-slate-700">
                Section du baccalauréat
                <input value={bacSection} onChange={(event) => setBacSection(event.target.value)} className="w-full rounded-lg border border-slate-200 px-3 py-2" />
              </label>
              <label className="space-y-1 text-sm font-medium text-slate-700">
                Moyenne sur 20
                <input type="number" min="0" max="20" step="0.01" value={bacAverage} onChange={(event) => setBacAverage(event.target.value)} className="w-full rounded-lg border border-slate-200 px-3 py-2" />
              </label>
              <label className="space-y-1 text-sm font-medium text-slate-700 md:col-span-2">
                Notes ou informations complémentaires
                <textarea value={notes} onChange={(event) => setNotes(event.target.value)} rows={3} className="w-full rounded-lg border border-slate-200 px-3 py-2" />
              </label>
              {error && <p role="alert" className="text-sm text-red-700 md:col-span-2">{error}</p>}
              {success && <p role="status" className="text-sm text-[#0F6E56] md:col-span-2">{success}</p>}
              <button disabled={loading || programs.length === 0} className="rounded-lg bg-[#185FA5] px-5 py-2.5 text-sm font-semibold text-white hover:bg-[#042C53] disabled:opacity-50 md:col-span-2">
                {loading ? "Envoi..." : "Soumettre ma demande"}
              </button>
            </form>

            <section className="space-y-3">
              <h2 className="text-xl font-bold text-[#042C53]">Mes candidatures</h2>
              {applications.length === 0 ? (
                <p className="rounded-xl bg-white p-4 text-sm text-slate-600">Aucune demande pour le moment.</p>
              ) : (
                <div className="grid gap-3 md:grid-cols-2">
                  {applications.map((application) => (
                    <article key={application.id} className="rounded-xl border border-slate-200 bg-white p-4">
                      <p className="text-xs font-semibold uppercase text-[#0F6E56]">{application.application_type.replace("_", " ")}</p>
                      <h3 className="mt-1 font-bold text-[#042C53]">{application.program.name}</h3>
                      <p className="mt-2 text-sm text-slate-600">Statut : <strong>{application.status.replace("_", " ")}</strong></p>
                      {application.notes && <p className="mt-1 text-sm text-slate-500">{application.notes}</p>}
                    </article>
                  ))}
                </div>
              )}
            </section>

            <section className="space-y-3">
              <h2 className="text-xl font-bold text-[#042C53]">Mes entretiens</h2>
              {interviews.length === 0 ? (
                <p className="rounded-xl bg-white p-4 text-sm text-slate-600">Aucun entretien planifié.</p>
              ) : (
                <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
                  <table className="w-full text-left text-sm">
                    <thead className="bg-slate-50 text-slate-600"><tr><th className="p-3">Date</th><th className="p-3">Mode</th><th className="p-3">Statut</th></tr></thead>
                    <tbody>{interviews.map((interview) => <tr key={interview.id} className="border-t border-slate-100"><td className="p-3">{new Date(interview.scheduled_at).toLocaleString("fr-FR")}</td><td className="p-3">{interview.mode.replace("_", " ")}</td><td className="p-3">{interview.status}</td></tr>)}</tbody>
                  </table>
                </div>
              )}
            </section>
          </>
        )}
      </main>
    </div>
  );
}
