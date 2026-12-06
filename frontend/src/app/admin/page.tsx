"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import SiteHeader from "@/components/SiteHeader";
import { useAuth } from "@/context/AuthContext";
import {
  Application,
  ApplicationStatus,
  createInterview,
  createProgram,
  deactivateProgram,
  getApplications,
  getPrograms,
  Program,
  updateApplicationStatus,
  updateProgram,
} from "@/lib/api";

const ADMIN_ROLES = ["admin", "direction", "responsable_iit", "responsable_isb"];

interface ProgramForm {
  school: string;
  cycle: string;
  name: string;
  duration_years: string;
  tuition_fee_tnd: string;
  admission_conditions: string;
  description: string;
}

const EMPTY_FORM: ProgramForm = {
  school: "IIT",
  cycle: "Licence",
  name: "",
  duration_years: "3",
  tuition_fee_tnd: "0",
  admission_conditions: "",
  description: "",
};

function localDateAfter(days: number): string {
  const date = new Date();
  date.setDate(date.getDate() + days);
  date.setMinutes(date.getMinutes() - date.getTimezoneOffset());
  return date.toISOString().slice(0, 16);
}

export default function AdminPage() {
  const { user, token, loading: authLoading } = useAuth();
  const [programs, setPrograms] = useState<Program[]>([]);
  const [applications, setApplications] = useState<Application[]>([]);
  const [form, setForm] = useState<ProgramForm>(EMPTY_FORM);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [interviewDates, setInterviewDates] = useState<Record<number, string>>({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const refresh = useCallback(async () => {
    if (!token) return;
    const schoolScope =
      user?.role === "responsable_iit"
        ? "IIT"
        : user?.role === "responsable_isb"
          ? "ISB"
          : undefined;
    const [activePrograms, allApplications] = await Promise.all([
      getPrograms(schoolScope, undefined, undefined, token),
      getApplications(token),
    ]);
    setPrograms(activePrograms);
    setApplications(allApplications);
  }, [token, user?.role]);

  useEffect(() => {
    if (!token || !user || !ADMIN_ROLES.includes(user.role)) return;
    let active = true;
    const schoolScope =
      user.role === "responsable_iit"
        ? "IIT"
        : user.role === "responsable_isb"
          ? "ISB"
          : undefined;
    Promise.all([
      getPrograms(schoolScope, undefined, undefined, token),
      getApplications(token),
    ])
      .then(([activePrograms, allApplications]) => {
        if (active) {
          setPrograms(activePrograms);
          setApplications(allApplications);
        }
      })
      .catch((loadError: unknown) => {
        if (active) setError(loadError instanceof Error ? loadError.message : "Erreur de chargement.");
      });
    return () => {
      active = false;
    };
  }, [token, user]);

  function formPayload() {
    return {
      school:
        user?.role === "responsable_iit"
          ? "IIT"
          : user?.role === "responsable_isb"
            ? "ISB"
            : form.school,
      cycle: form.cycle,
      name: form.name,
      duration_years: Number(form.duration_years),
      tuition_fee_tnd: Number(form.tuition_fee_tnd),
      admission_conditions: form.admission_conditions,
      description: form.description || undefined,
    };
  }

  async function handleSaveProgram(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!token) return;
    setLoading(true);
    setError("");
    setNotice("");
    try {
      const payload = formPayload();
      if (editingId === null) {
        await createProgram(token, payload);
      } else {
        await updateProgram(token, editingId, payload);
      }
      setForm(EMPTY_FORM);
      setEditingId(null);
      setNotice(editingId === null ? "Formation créée." : "Formation mise à jour.");
      await refresh();
    } catch (saveError: unknown) {
      setError(saveError instanceof Error ? saveError.message : "Impossible d'enregistrer la formation.");
    } finally {
      setLoading(false);
    }
  }

  function startEditing(program: Program) {
    setEditingId(program.id);
    setForm({
      school: program.school,
      cycle: program.cycle,
      name: program.name,
      duration_years: String(program.duration_years),
      tuition_fee_tnd: String(program.tuition_fee_tnd),
      admission_conditions: program.admission_conditions,
      description: program.description || "",
    });
  }

  async function handleDeactivate(program: Program) {
    if (!token || !window.confirm(`Désactiver « ${program.name} » ?`)) return;
    setError("");
    setNotice("");
    try {
      await deactivateProgram(token, program.id);
      setNotice("Formation désactivée.");
      await refresh();
    } catch (deactivateError: unknown) {
      setError(deactivateError instanceof Error ? deactivateError.message : "Impossible de désactiver la formation.");
    }
  }

  async function handleStatusChange(application: Application, nextStatus: ApplicationStatus) {
    if (!token) return;
    setError("");
    try {
      await updateApplicationStatus(token, application.id, nextStatus);
      await refresh();
    } catch (statusError: unknown) {
      setError(statusError instanceof Error ? statusError.message : "Impossible de modifier le statut.");
    }
  }

  async function handleScheduleInterview(application: Application) {
    if (!token) return;
    const scheduledAt = interviewDates[application.id];
    if (!scheduledAt) {
      setError("Choisissez une date pour planifier l'entretien.");
      return;
    }
    setError("");
    setNotice("");
    try {
      await createInterview(token, {
        application_id: application.id,
        scheduled_at: scheduledAt,
        mode: "en_ligne",
      });
      setNotice(`Entretien planifié pour la candidature #${application.id}.`);
    } catch (scheduleError: unknown) {
      setError(scheduleError instanceof Error ? scheduleError.message : "Impossible de planifier l'entretien.");
    }
  }

  return (
    <div className="min-h-screen bg-[#F8FAFC] text-slate-900">
      <SiteHeader />
      <main className="mx-auto max-w-7xl space-y-8 px-6 py-10">
        <div>
          <p className="text-sm font-semibold text-[#0F6E56]">Gestion SmartCampus</p>
          <h1 className="mt-1 text-3xl font-bold text-[#042C53]">Espace administration</h1>
        </div>
        {authLoading ? (
          <p className="text-sm text-slate-600">Vérification des autorisations...</p>
        ) : !user || !ADMIN_ROLES.includes(user.role) ? (
          <p className="rounded-xl border border-slate-200 bg-white p-5 text-sm text-slate-700">
            Cette page est réservée aux rôles admin, direction et responsables IIT/ISB.
          </p>
        ) : (
          <>
            {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
            {notice && <p role="status" className="rounded-lg bg-[#E1F5EE] p-3 text-sm text-[#0F6E56]">{notice}</p>}

            <section className="space-y-4">
              <h2 className="text-xl font-bold text-[#042C53]">Catalogue des formations</h2>
              <form onSubmit={handleSaveProgram} className="grid gap-3 rounded-2xl border border-slate-200 bg-white p-5 sm:grid-cols-2 lg:grid-cols-4">
                <h3 className="font-semibold text-[#042C53] sm:col-span-2 lg:col-span-4">
                  {editingId === null ? "Ajouter une formation" : `Modifier la formation #${editingId}`}
                </h3>
                <select
                  aria-label="Établissement"
                  value={user.role === "responsable_iit" ? "IIT" : user.role === "responsable_isb" ? "ISB" : form.school}
                  disabled={user.role === "responsable_iit" || user.role === "responsable_isb"}
                  onChange={(event) => setForm({ ...form, school: event.target.value })}
                  className="rounded-lg border border-slate-200 px-3 py-2 text-sm disabled:bg-slate-100"
                >
                  {(user.role === "responsable_iit" ? ["IIT"] : user.role === "responsable_isb" ? ["ISB"] : ["IIT", "ISB", "2i2S", "ISA"]).map((school) => <option key={school}>{school}</option>)}
                </select>
                <input required aria-label="Cycle" value={form.cycle} onChange={(event) => setForm({ ...form, cycle: event.target.value })} placeholder="Cycle" className="rounded-lg border border-slate-200 px-3 py-2 text-sm" />
                <input required aria-label="Nom de la formation" value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} placeholder="Nom" className="rounded-lg border border-slate-200 px-3 py-2 text-sm" />
                <input required type="number" min="1" aria-label="Durée en années" value={form.duration_years} onChange={(event) => setForm({ ...form, duration_years: event.target.value })} className="rounded-lg border border-slate-200 px-3 py-2 text-sm" />
                <input required type="number" min="0" step="0.01" aria-label="Tarif en TND" value={form.tuition_fee_tnd} onChange={(event) => setForm({ ...form, tuition_fee_tnd: event.target.value })} placeholder="Tarif TND" className="rounded-lg border border-slate-200 px-3 py-2 text-sm" />
                <input required aria-label="Conditions d'admission" value={form.admission_conditions} onChange={(event) => setForm({ ...form, admission_conditions: event.target.value })} placeholder="Conditions d'admission" className="rounded-lg border border-slate-200 px-3 py-2 text-sm sm:col-span-2" />
                <input aria-label="Description" value={form.description} onChange={(event) => setForm({ ...form, description: event.target.value })} placeholder="Description (facultative)" className="rounded-lg border border-slate-200 px-3 py-2 text-sm sm:col-span-2" />
                <div className="flex gap-2 sm:col-span-2 lg:col-span-4">
                  <button disabled={loading} className="rounded-lg bg-[#185FA5] px-4 py-2 text-sm font-semibold text-white hover:bg-[#042C53] disabled:opacity-50">
                    {loading ? "Enregistrement..." : editingId === null ? "Ajouter" : "Enregistrer"}
                  </button>
                  {editingId !== null && <button type="button" onClick={() => { setEditingId(null); setForm(EMPTY_FORM); }} className="rounded-lg border border-slate-200 px-4 py-2 text-sm">Annuler</button>}
                </div>
              </form>

              <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white">
                <table className="w-full min-w-[700px] text-left text-sm">
                  <thead className="bg-slate-50 text-slate-600"><tr><th className="p-3">Établissement</th><th className="p-3">Formation</th><th className="p-3">Cycle</th><th className="p-3">Tarif annuel</th><th className="p-3">Actions</th></tr></thead>
                  <tbody>
                    {programs.map((program) => (
                      <tr key={program.id} className="border-t border-slate-100">
                        <td className="p-3">{program.school}</td><td className="p-3 font-medium">{program.name}</td><td className="p-3">{program.cycle}</td><td className="p-3">{program.tuition_fee_tnd.toLocaleString()} TND</td>
                        <td className="space-x-2 p-3">
                          <button type="button" onClick={() => startEditing(program)} className="font-semibold text-[#185FA5] hover:underline">Modifier</button>
                          <button type="button" onClick={() => handleDeactivate(program)} className="font-semibold text-red-700 hover:underline">Désactiver</button>
                        </td>
                      </tr>
                    ))}
                    {programs.length === 0 && <tr><td className="p-4 text-slate-500" colSpan={5}>Aucune formation active.</td></tr>}
                  </tbody>
                </table>
              </div>
            </section>

            <section className="space-y-4">
              <h2 className="text-xl font-bold text-[#042C53]">Candidatures</h2>
              {applications.length === 0 ? (
                <p className="rounded-xl bg-white p-4 text-sm text-slate-600">Aucune candidature reçue.</p>
              ) : (
                <div className="space-y-3">
                  {applications.map((application) => (
                    <article key={application.id} className="grid gap-4 rounded-xl border border-slate-200 bg-white p-4 lg:grid-cols-[1fr_auto]">
                      <div>
                        <p className="text-xs font-semibold uppercase text-[#0F6E56]">#{application.id} · {application.application_type.replace("_", " ")}</p>
                        <h3 className="mt-1 font-bold text-[#042C53]">{application.program.name}</h3>
                        <p className="mt-1 text-sm text-slate-600">Candidat {application.user_id} · Statut {application.status}</p>
                        <p className="text-sm text-slate-500">Bac {application.bac_section || "non renseigné"} · moyenne {application.bac_average ?? "non renseignée"}</p>
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        <select aria-label={`Statut candidature ${application.id}`} value={application.status} onChange={(event) => handleStatusChange(application, event.target.value as ApplicationStatus)} className="rounded-lg border border-slate-200 px-3 py-2 text-sm">
                          <option value="en_attente">En attente</option><option value="en_cours">En cours</option><option value="acceptee">Acceptée</option><option value="refusee">Refusée</option>
                        </select>
                        {user.role !== "direction" && (
                          <>
                            <input aria-label={`Date entretien candidature ${application.id}`} type="datetime-local" value={interviewDates[application.id] || localDateAfter(2)} onChange={(event) => setInterviewDates({ ...interviewDates, [application.id]: event.target.value })} className="rounded-lg border border-slate-200 px-2 py-2 text-sm" />
                            <button type="button" onClick={() => handleScheduleInterview(application)} className="rounded-lg bg-[#0F6E56] px-3 py-2 text-sm font-semibold text-white hover:bg-[#0a5542]">Planifier un entretien</button>
                          </>
                        )}
                      </div>
                    </article>
                  ))}
                </div>
              )}
            </section>
          </>
        )}
      </main>
    </div>
  );
}
