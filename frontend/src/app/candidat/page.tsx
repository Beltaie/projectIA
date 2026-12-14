"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import SiteHeader from "@/components/SiteHeader";
import { useAuth } from "@/context/AuthContext";
import {
  addEquivalenceCourse,
  Application,
  cancelApplication,
  cancelInteractiveInterview,
  cancelInterviewSlot,
  compareEquivalenceDossier,
  confirmInterviewSlot,
  createApplication,
  createEquivalenceDossier,
  deleteDraftApplication,
  deleteEquivalenceCourse,
  EquivalenceComparisonResult,
  EquivalenceDossierDetail,
  EquivalenceDossierSummary,
  EquivalenceReport,
  evaluateInteractiveInterview,
  generateEquivalenceReport,
  getEquivalenceDossier,
  getEquivalenceReport,
  getInteractiveInterviewDetail,
  getInterviewEvaluationReport,
  getMyApplications,
  getMyInteractiveInterviews,
  getMyInterviews,
  getPrograms,
  InteractiveInterviewDetail,
  InteractiveInterviewSessionSummary,
  InterviewEvaluationReport,
  InterviewSlot,
  listInterviewSlots,
  listMyEquivalenceDossiers,
  Program,
  startInteractiveInterview,
  submitApplication,
  submitEquivalenceDossier,
  submitInteractiveAnswer,
  uploadEquivalenceDocument,
  verifyEquivalenceCourse,
} from "@/lib/api";

type CandidateTab = "prereg" | "rdv" | "equivalences" | "interview";
const ELIGIBLE_STATUSES = new Set([
  "SUBMITTED",
  "UNDER_REVIEW",
  "INTERVIEW_REQUIRED",
  "WAITLISTED",
]);

export default function CandidatePage() {
  const { user, token, loading: authLoading } = useAuth();
  const [tab, setTab] = useState<CandidateTab>("prereg");
  const [programs, setPrograms] = useState<Program[]>([]);
  const [applications, setApplications] = useState<Application[]>([]);
  const [availableSlots, setAvailableSlots] = useState<InterviewSlot[]>([]);
  const [myInterviews, setMyInterviews] = useState<InterviewSlot[]>([]);
  const [dossiers, setDossiers] = useState<EquivalenceDossierSummary[]>([]);
  const [activeDossier, setActiveDossier] = useState<EquivalenceDossierDetail | null>(null);
  const [eqComparison, setEqComparison] = useState<EquivalenceComparisonResult | null>(null);
  const [eqReport, setEqReport] = useState<EquivalenceReport | null>(null);
  const [intSessions, setIntSessions] = useState<InteractiveInterviewSessionSummary[]>([]);
  const [activeSession, setActiveSession] = useState<InteractiveInterviewDetail | null>(null);
  const [intReport, setIntReport] = useState<InterviewEvaluationReport | null>(null);

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Form states — SA-74 Préinscription
  const [programId, setProgramId] = useState("");
  const [academicYear, setAcademicYear] = useState("2026/2027");
  const [phone, setPhone] = useState("");
  const [bacType, setBacType] = useState("");
  const [bacYear, setBacYear] = useState("2024");
  const [bacAverage, setBacAverage] = useState("");
  const [currentLevel, setCurrentLevel] = useState("Terminale");
  const [targetCampus, setTargetCampus] = useState<"IIT" | "ISB" | "ALL">("IIT");
  const [motivation, setMotivation] = useState("");

  // Form states — SA-75 RDV
  const [bookingAppId, setBookingAppId] = useState("");

  // Form states — SA-70..72 Équivalences
  const [eqProgramId, setEqProgramId] = useState("");
  const [prevInstitution, setPrevInstitution] = useState("");
  const [prevDiploma, setPrevDiploma] = useState("");
  const [docKind, setDocKind] = useState<"TRANSCRIPT" | "COURSE_DESCRIPTION">("TRANSCRIPT");
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [courseCode, setCourseCode] = useState("");
  const [courseTitle, setCourseTitle] = useState("");
  const [courseCredits, setCourseCredits] = useState("");
  const [courseHours, setCourseHours] = useState("");

  // Form states — SA-79/80 Entretien interactif
  const [intAppId, setIntAppId] = useState("");
  const [genMode, setGenMode] = useState<"BANK_FIRST" | "BANK_ONLY" | "LLM_GENERATED">("BANK_FIRST");
  const [totalQ, setTotalQ] = useState("5");
  const [intUseLlm, setIntUseLlm] = useState(false);
  const [answerText, setAnswerText] = useState("");

  const refreshAll = useCallback(async () => {
    if (!token || user?.role !== "candidat") return;
    const [progs, apps, slots, interviews, eqList, sessionList] = await Promise.all([
      getPrograms(),
      getMyApplications(token),
      listInterviewSlots(token),
      getMyInterviews(token),
      listMyEquivalenceDossiers(token),
      getMyInteractiveInterviews(token),
    ]);
    setPrograms(progs);
    setApplications(apps);
    setAvailableSlots(slots);
    setMyInterviews(interviews);
    setDossiers(eqList);
    setIntSessions(sessionList);
    if (progs.length > 0) {
      setProgramId((cur) => cur || String(progs[0].id));
      const eng = progs.find((p) => p.cycle === "Ingénieur") || progs[0];
      setEqProgramId((cur) => cur || String(eng.id));
    }
    const eligible = apps.filter((a) => ELIGIBLE_STATUSES.has(a.status));
    if (eligible.length > 0) {
      setBookingAppId((cur) => cur || String(eligible[0].id));
      setIntAppId((cur) => cur || String(eligible[0].id));
    }
  }, [token, user?.role]);

  useEffect(() => {
    if (!token || user?.role !== "candidat") return;
    let active = true;
    void (async () => {
      try {
        await refreshAll();
      } catch (err: unknown) {
        if (active) setError(err instanceof Error ? err.message : "Erreur de chargement.");
      }
    })();
    return () => {
      active = false;
    };
  }, [token, user?.role, refreshAll]);

  async function runAction(fn: () => Promise<void>) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await fn();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Une erreur est survenue.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCreatePrereg(submitDirectly: boolean) {
    if (!token || !programId) return;
    await runAction(async () => {
      const app = await createApplication(token, {
        program_id: Number(programId),
        academic_year: academicYear,
        phone: phone || undefined,
        bac_type: bacType || undefined,
        bac_year: bacYear ? Number(bacYear) : undefined,
        bac_average: bacAverage ? Number(bacAverage) : undefined,
        current_level: currentLevel || undefined,
        target_campus: targetCampus,
        motivation_text: motivation || undefined,
        submit: submitDirectly,
      });
      await refreshAll();
      setNotice(
        submitDirectly
          ? `Préinscription ${app.application_number} soumise avec succès.`
          : `Brouillon ${app.application_number} enregistré.`,
      );
    });
  }

  async function openDossier(id: number) {
    if (!token) return;
    await runAction(async () => {
      const detail = await getEquivalenceDossier(token, id);
      setActiveDossier(detail);
      setEqComparison(null);
      try {
        setEqReport(await getEquivalenceReport(token, id));
      } catch {
        setEqReport(null);
      }
    });
  }

  async function handleCreateDossier(e: FormEvent) {
    e.preventDefault();
    if (!token || !eqProgramId) return;
    await runAction(async () => {
      const detail = await createEquivalenceDossier(token, {
        target_program_id: Number(eqProgramId),
        academic_year: academicYear,
        previous_institution: prevInstitution || undefined,
        previous_diploma: prevDiploma || undefined,
      });
      setActiveDossier(detail);
      setEqComparison(null);
      setEqReport(null);
      await refreshAll();
      setNotice(`Dossier ${detail.dossier_number} créé.`);
    });
  }

  async function handleUploadDoc(e: FormEvent) {
    e.preventDefault();
    if (!token || !activeDossier || !uploadFile) return;
    await runAction(async () => {
      const res = await uploadEquivalenceDocument(token, activeDossier.id, uploadFile, docKind);
      setUploadFile(null);
      const detail = await getEquivalenceDossier(token, activeDossier.id);
      setActiveDossier(detail);
      await refreshAll();
      setNotice(
        `Document « ${res.document.original_filename} » traité (${res.document.extraction_status}) — ${res.extracted_courses.length} matière(s) extraite(s).`,
      );
    });
  }

  async function handleAddCourse(e: FormEvent) {
    e.preventDefault();
    if (!token || !activeDossier || !courseTitle.trim()) return;
    await runAction(async () => {
      await addEquivalenceCourse(token, activeDossier.id, {
        code: courseCode || undefined,
        title: courseTitle.trim(),
        credits: courseCredits ? Number(courseCredits) : undefined,
        hours_total: courseHours ? Number(courseHours) : undefined,
      });
      setCourseCode("");
      setCourseTitle("");
      setCourseCredits("");
      setCourseHours("");
      setActiveDossier(await getEquivalenceDossier(token, activeDossier.id));
      await refreshAll();
    });
  }

  async function handleStartInteractive(e: FormEvent) {
    e.preventDefault();
    if (!token) return;
    await runAction(async () => {
      const detail = await startInteractiveInterview(token, {
        application_id: intAppId ? Number(intAppId) : undefined,
        generation_mode: genMode,
        total_questions: Number(totalQ),
        use_llm: intUseLlm,
      });
      setActiveSession(detail);
      setIntReport(null);
      await refreshAll();
      setNotice(
        detail.resumed
          ? `Reprise de la session ${detail.session.session_number}.`
          : `Session ${detail.session.session_number} démarrée.`,
      );
    });
  }

  async function handleSendInterviewAnswer(skip: boolean) {
    if (!token || !activeSession) return;
    await runAction(async () => {
      const res = await submitInteractiveAnswer(token, activeSession.session.id, {
        answer_text: skip ? undefined : answerText,
        skip,
        use_llm: intUseLlm,
      });
      setAnswerText("");
      const updated = await getInteractiveInterviewDetail(token, activeSession.session.id);
      setActiveSession(updated);
      await refreshAll();
      if (res.completed) {
        setNotice("Entretien terminé ! Vous pouvez maintenant générer votre évaluation SA-80.");
      }
    });
  }

  const eligibleApplications = applications.filter((a) => ELIGIBLE_STATUSES.has(a.status));

  return (
    <div className="min-h-screen bg-[#F8FAFC] text-slate-900">
      <SiteHeader />
      <main className="mx-auto max-w-6xl space-y-6 px-6 py-8">
        <div>
          <p className="text-sm font-semibold text-[#0F6E56]">Espace candidat</p>
          <h1 className="mt-1 text-3xl font-bold text-[#042C53]">Mes démarches SmartCampus</h1>
        </div>

        {authLoading ? (
          <p className="text-sm text-slate-600">Chargement du compte...</p>
        ) : user?.role !== "candidat" ? (
          <p className="rounded-xl border border-slate-200 bg-white p-5 text-sm text-slate-700">
            Connectez-vous avec un compte candidat pour accéder à cet espace.
          </p>
        ) : (
          <>
            <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
              {(
                [
                  ["prereg", "Préinscriptions (SA-74)"],
                  ["rdv", "Rendez-vous (SA-75)"],
                  ["equivalences", "Équivalences (SA-70..72)"],
                  ["interview", "Entretien interactif & Rapport (SA-79/80)"],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setTab(key)}
                  className={`rounded-lg px-4 py-2 text-sm font-medium transition ${
                    tab === key
                      ? "bg-[#185FA5] text-white"
                      : "border border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>

            {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
            {notice && <p role="status" className="rounded-lg bg-[#E1F5EE] p-3 text-sm text-[#0F6E56]">{notice}</p>}

            {/* 1. PRÉINSCRIPTIONS (SA-74) */}
            {tab === "prereg" && (
              <div className="space-y-6">
                <section className="grid gap-4 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm md:grid-cols-3">
                  <h2 className="text-lg font-bold text-[#042C53] md:col-span-3">Nouvelle préinscription</h2>
                  <label className="space-y-1 text-xs font-medium text-slate-700">
                    Formation visée
                    <select value={programId} onChange={(e) => setProgramId(e.target.value)} className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm">
                      {programs.map((p) => (
                        <option key={p.id} value={p.id}>{p.school} · {p.code} — {p.name}</option>
                      ))}
                    </select>
                  </label>
                  <label className="space-y-1 text-xs font-medium text-slate-700">
                    Année universitaire
                    <input value={academicYear} onChange={(e) => setAcademicYear(e.target.value)} className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm" />
                  </label>
                  <label className="space-y-1 text-xs font-medium text-slate-700">
                    Téléphone
                    <input value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="+21622334455" className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm" />
                  </label>
                  <label className="space-y-1 text-xs font-medium text-slate-700">
                    Type / Section de Bac
                    <input value={bacType} onChange={(e) => setBacType(e.target.value)} placeholder="Maths, Info, Sciences..." className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm" />
                  </label>
                  <label className="space-y-1 text-xs font-medium text-slate-700">
                    Année du Bac
                    <input type="number" value={bacYear} onChange={(e) => setBacYear(e.target.value)} className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm" />
                  </label>
                  <label className="space-y-1 text-xs font-medium text-slate-700">
                    Moyenne (/20)
                    <input type="number" step="0.01" min="0" max="20" value={bacAverage} onChange={(e) => setBacAverage(e.target.value)} className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm" />
                  </label>
                  <label className="space-y-1 text-xs font-medium text-slate-700">
                    Niveau actuel
                    <input value={currentLevel} onChange={(e) => setCurrentLevel(e.target.value)} className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm" />
                  </label>
                  <label className="space-y-1 text-xs font-medium text-slate-700">
                    Campus cible
                    <select value={targetCampus} onChange={(e) => setTargetCampus(e.target.value as "IIT" | "ISB" | "ALL")} className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm">
                      <option value="IIT">IIT</option>
                      <option value="ISB">ISB</option>
                      <option value="ALL">IIT & ISB</option>
                    </select>
                  </label>
                  <label className="space-y-1 text-xs font-medium text-slate-700 md:col-span-3">
                    Motivation
                    <textarea value={motivation} onChange={(e) => setMotivation(e.target.value)} rows={2} className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm" />
                  </label>
                  <div className="flex flex-wrap gap-3 md:col-span-3">
                    <button type="button" disabled={busy || !programId} onClick={() => void handleCreatePrereg(false)} className="rounded-lg border border-[#185FA5] px-4 py-2 text-sm font-semibold text-[#185FA5] hover:bg-[#E6F1FB] disabled:opacity-50">
                      Enregistrer en brouillon
                    </button>
                    <button type="button" disabled={busy || !programId} onClick={() => void handleCreatePrereg(true)} className="rounded-lg bg-[#185FA5] px-4 py-2 text-sm font-semibold text-white hover:bg-[#042C53] disabled:opacity-50">
                      Soumettre directement
                    </button>
                  </div>
                </section>

                <section className="space-y-3">
                  <h2 className="text-lg font-bold text-[#042C53]">Mes candidatures ({applications.length})</h2>
                  <div className="grid gap-3 md:grid-cols-2">
                    {applications.map((app) => (
                      <article key={app.id} className="rounded-xl border border-slate-200 bg-white p-4 space-y-2">
                        <div className="flex items-center justify-between text-xs">
                          <span className="font-semibold text-[#0F6E56]">{app.application_number}</span>
                          <span className="rounded-full bg-slate-100 px-2.5 py-0.5 font-semibold text-slate-700">{app.status_label}</span>
                        </div>
                        <h3 className="font-bold text-[#042C53]">{app.program.name_fr} ({app.program.code})</h3>
                        <p className="text-xs text-slate-500">Année : {app.academic_year}</p>
                        {app.missing_required_fields.length > 0 && (
                          <p className="text-xs text-amber-700">Champs manquants pour soumettre : {app.missing_required_fields.join(", ")}</p>
                        )}
                        <div className="flex flex-wrap gap-2 pt-1">
                          {app.status === "DRAFT" && (
                            <>
                              <button type="button" disabled={busy} onClick={() => void runAction(async () => { await submitApplication(token!, app.id); await refreshAll(); })} className="rounded-md bg-[#0F6E56] px-3 py-1 text-xs font-semibold text-white">Soumettre</button>
                              <button type="button" disabled={busy} onClick={() => void runAction(async () => { await deleteDraftApplication(token!, app.id); await refreshAll(); })} className="rounded-md border border-red-200 px-3 py-1 text-xs text-red-700">Supprimer</button>
                            </>
                          )}
                          {ELIGIBLE_STATUSES.has(app.status) && (
                            <button type="button" disabled={busy} onClick={() => void runAction(async () => { await cancelApplication(token!, app.id); await refreshAll(); })} className="rounded-md border border-slate-200 px-3 py-1 text-xs text-slate-600">Annuler</button>
                          )}
                        </div>
                      </article>
                    ))}
                    {applications.length === 0 && <p className="rounded-xl bg-white p-4 text-sm text-slate-500">Aucune préinscription enregistrée.</p>}
                  </div>
                </section>
              </div>
            )}

            {/* 2. RENDEZ-VOUS D'ENTRETIEN (SA-75) */}
            {tab === "rdv" && (
              <div className="space-y-6">
                <section className="rounded-2xl border border-slate-200 bg-white p-6 space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <h2 className="text-lg font-bold text-[#042C53]">Créneaux disponibles</h2>
                    <select value={bookingAppId} onChange={(e) => setBookingAppId(e.target.value)} className="rounded-lg border border-slate-200 px-3 py-1.5 text-sm">
                      <option value="">Choisir une candidature éligible</option>
                      {eligibleApplications.map((a) => (
                        <option key={a.id} value={a.id}>{a.application_number} · {a.program.code}</option>
                      ))}
                    </select>
                  </div>
                  <div className="grid gap-3 md:grid-cols-2">
                    {availableSlots.map((slot) => (
                      <div key={slot.id} className="flex items-center justify-between rounded-xl border border-slate-200 p-4 text-sm">
                        <div>
                          <p className="font-semibold text-[#042C53]">Créneau #{slot.id} · {slot.institution_code || "Campus"}</p>
                          <p className="text-xs text-slate-600">{new Date(slot.scheduled_at).toLocaleString("fr-FR")} ({slot.duration_minutes} min · {slot.modality})</p>
                          {slot.location_or_link && <p className="text-xs text-slate-500">{slot.location_or_link}</p>}
                        </div>
                        <button
                          type="button"
                          disabled={busy || !bookingAppId}
                          onClick={() => void runAction(async () => {
                            await confirmInterviewSlot(token!, slot.id, Number(bookingAppId));
                            await refreshAll();
                            setNotice(`Créneau #${slot.id} réservé.`);
                          })}
                          className="rounded-lg bg-[#0F6E56] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#0a5542] disabled:opacity-50"
                        >
                          Réserver
                        </button>
                      </div>
                    ))}
                    {availableSlots.length === 0 && <p className="text-sm text-slate-500">Aucun créneau disponible.</p>}
                  </div>
                </section>

                <section className="rounded-2xl border border-slate-200 bg-white p-6 space-y-3">
                  <h2 className="text-lg font-bold text-[#042C53]">Mes rendez-vous réservés</h2>
                  {myInterviews.map((slot) => (
                    <div key={slot.id} className="flex items-center justify-between rounded-xl border border-slate-100 bg-slate-50 p-3 text-sm">
                      <div>
                        <strong>{slot.application_number || `Créneau #${slot.id}`}</strong> — {new Date(slot.scheduled_at).toLocaleString("fr-FR")} ({slot.modality}) · <span className="text-[#0F6E56]">{slot.status_label}</span>
                      </div>
                      {slot.status === "CONFIRMED" && (
                        <button type="button" disabled={busy} onClick={() => void runAction(async () => { await cancelInterviewSlot(token!, slot.id); await refreshAll(); })} className="rounded-md border border-red-200 px-3 py-1 text-xs text-red-700">
                          Annuler
                        </button>
                      )}
                    </div>
                  ))}
                  {myInterviews.length === 0 && <p className="text-sm text-slate-500">Aucun rendez-vous réservé.</p>}
                </section>
              </div>
            )}

            {/* 3. ÉQUIVALENCES (SA-70 / SA-71 / SA-72) */}
            {tab === "equivalences" && (
              <div className="space-y-6">
                <form onSubmit={handleCreateDossier} className="grid gap-3 rounded-2xl border border-slate-200 bg-white p-6 md:grid-cols-4">
                  <h2 className="text-lg font-bold text-[#042C53] md:col-span-4">Créer un dossier d&apos;équivalence (SA-70)</h2>
                  <select value={eqProgramId} onChange={(e) => setEqProgramId(e.target.value)} className="rounded-lg border border-slate-200 px-3 py-2 text-sm">
                    {programs.map((p) => <option key={p.id} value={p.id}>{p.school} · {p.code}</option>)}
                  </select>
                  <input value={prevInstitution} onChange={(e) => setPrevInstitution(e.target.value)} placeholder="Établissement d'origine" className="rounded-lg border border-slate-200 px-3 py-2 text-sm" />
                  <input value={prevDiploma} onChange={(e) => setPrevDiploma(e.target.value)} placeholder="Diplôme précédent" className="rounded-lg border border-slate-200 px-3 py-2 text-sm" />
                  <button type="submit" disabled={busy} className="rounded-lg bg-[#185FA5] px-4 py-2 text-sm font-semibold text-white">Créer le dossier</button>
                </form>

                <div className="grid gap-4 lg:grid-cols-12">
                  <div className="space-y-2 lg:col-span-4">
                    <h3 className="font-bold text-[#042C53]">Mes dossiers ({dossiers.length})</h3>
                    {dossiers.map((d) => (
                      <button
                        key={d.id}
                        type="button"
                        onClick={() => void openDossier(d.id)}
                        className={`w-full rounded-xl border p-3 text-left text-sm ${
                          activeDossier?.id === d.id ? "border-[#185FA5] bg-[#E6F1FB]/50" : "border-slate-200 bg-white"
                        }`}
                      >
                        <p className="font-bold text-[#042C53]">{d.dossier_number}</p>
                        <p className="text-xs text-slate-600">{d.target_program_code} · {d.status}</p>
                        <p className="text-xs text-slate-500">{d.documents_count} doc(s) · {d.courses_count} matière(s)</p>
                      </button>
                    ))}
                  </div>

                  <div className="space-y-4 lg:col-span-8">
                    {activeDossier ? (
                      <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div>
                            <h3 className="text-lg font-bold text-[#042C53]">{activeDossier.dossier_number} — {activeDossier.target_program_name}</h3>
                            <p className="text-xs text-slate-500">Statut : {activeDossier.status}</p>
                          </div>
                          <div className="flex flex-wrap gap-2">
                            {activeDossier.status === "DRAFT" && (
                              <button type="button" disabled={busy} onClick={() => void runAction(async () => { setActiveDossier(await submitEquivalenceDossier(token!, activeDossier.id)); await refreshAll(); })} className="rounded-lg bg-[#0F6E56] px-3 py-1.5 text-xs font-semibold text-white">Soumettre</button>
                            )}
                            <button type="button" disabled={busy} onClick={() => void runAction(async () => { setEqComparison(await compareEquivalenceDossier(token!, activeDossier.id)); })} className="rounded-lg border border-[#185FA5] px-3 py-1.5 text-xs font-semibold text-[#185FA5]">Comparer (SA-71)</button>
                            <button type="button" disabled={busy} onClick={() => void runAction(async () => { setEqReport(await generateEquivalenceReport(token!, activeDossier.id)); await refreshAll(); setActiveDossier(await getEquivalenceDossier(token!, activeDossier.id)); })} className="rounded-lg bg-[#185FA5] px-3 py-1.5 text-xs font-semibold text-white">Générer rapport (SA-72)</button>
                          </div>
                        </div>

                        {activeDossier.status === "DRAFT" && (
                          <>
                            <form onSubmit={handleUploadDoc} className="flex flex-wrap items-center gap-2 rounded-xl bg-slate-50 p-3">
                              <select value={docKind} onChange={(e) => setDocKind(e.target.value as "TRANSCRIPT" | "COURSE_DESCRIPTION")} className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs">
                                <option value="TRANSCRIPT">Relevé de notes</option>
                                <option value="COURSE_DESCRIPTION">Descriptif matière</option>
                              </select>
                              <input type="file" accept=".pdf,.docx" onChange={(e) => setUploadFile(e.target.files?.[0] || null)} className="text-xs" />
                              <button type="submit" disabled={busy || !uploadFile} className="rounded-lg bg-[#185FA5] px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50">Importer PDF/DOCX</button>
                            </form>

                            <form onSubmit={handleAddCourse} className="grid gap-2 sm:grid-cols-6">
                              <input value={courseCode} onChange={(e) => setCourseCode(e.target.value)} placeholder="Code" className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs" />
                              <input required value={courseTitle} onChange={(e) => setCourseTitle(e.target.value)} placeholder="Intitulé matière *" className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs sm:col-span-2" />
                              <input type="number" step="0.5" value={courseCredits} onChange={(e) => setCourseCredits(e.target.value)} placeholder="Crédits" className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs" />
                              <input type="number" step="0.5" value={courseHours} onChange={(e) => setCourseHours(e.target.value)} placeholder="VH (h)" className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs" />
                              <button type="submit" disabled={busy} className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700">+ Matière</button>
                            </form>
                          </>
                        )}

                        <div className="space-y-1.5">
                          <h4 className="text-xs font-bold uppercase text-slate-500">Matières du dossier ({activeDossier.courses.length})</h4>
                          {activeDossier.courses.map((c) => (
                            <div key={c.id} className="flex items-center justify-between rounded-lg border border-slate-100 px-3 py-2 text-xs">
                              <span><strong>{c.code || "—"}</strong> · {c.title} ({c.credits ?? "?"} ECTS, {c.hours_total ?? "?"}h)</span>
                              <div className="flex items-center gap-2">
                                {!c.is_verified_by_candidate && activeDossier.status === "DRAFT" && (
                                  <button type="button" onClick={() => void runAction(async () => { await verifyEquivalenceCourse(token!, activeDossier.id, c.id); setActiveDossier(await getEquivalenceDossier(token!, activeDossier.id)); })} className="text-[#0F6E56] font-semibold">Vérifier</button>
                                )}
                                {c.is_verified_by_candidate && <span className="text-[#0F6E56]">✓ Vérifiée</span>}
                                {activeDossier.status === "DRAFT" && (
                                  <button type="button" onClick={() => void runAction(async () => { await deleteEquivalenceCourse(token!, activeDossier.id, c.id); setActiveDossier(await getEquivalenceDossier(token!, activeDossier.id)); })} className="text-red-600">✕</button>
                                )}
                              </div>
                            </div>
                          ))}
                        </div>

                        {eqComparison && (
                          <div className="rounded-xl border border-[#185FA5]/30 bg-[#E6F1FB]/50 p-4 text-xs space-y-1">
                            <p className="font-bold text-[#042C53]">Comparaison indicative : {eqComparison.indicative_equivalence_rate.toFixed(1)} %</p>
                            <p>Validées : {eqComparison.matched_courses_count} · Partielles : {eqComparison.partial_courses_count} · Manquantes : {eqComparison.missing_courses_count}</p>
                            <p className="text-slate-500">{eqComparison.disclaimer}</p>
                          </div>
                        )}

                        {eqReport && (
                          <div className="rounded-xl border border-[#0F6E56]/30 bg-[#E1F5EE]/60 p-4 text-xs space-y-1">
                            <p className="font-bold text-[#0F6E56]">Rapport SA-72 — Statut : {eqReport.status_label} ({eqReport.indicative_equivalence_rate.toFixed(1)} %)</p>
                            {eqReport.decision_comment && <p>Commentaire responsable : {eqReport.decision_comment}</p>}
                          </div>
                        )}
                      </div>
                    ) : (
                      <p className="rounded-xl bg-white p-6 text-sm text-slate-500">Sélectionnez ou créez un dossier d&apos;équivalence.</p>
                    )}
                  </div>
                </div>
              </div>
            )}

            {/* 4. ENTRETIEN INTERACTIF & RAPPORT (SA-79 / SA-80) */}
            {tab === "interview" && (
              <div className="space-y-6">
                <form onSubmit={handleStartInteractive} className="grid gap-3 rounded-2xl border border-slate-200 bg-white p-6 md:grid-cols-5">
                  <h2 className="text-lg font-bold text-[#042C53] md:col-span-5">Démarrer ou reprendre un entretien interactif (SA-79)</h2>
                  <select value={intAppId} onChange={(e) => setIntAppId(e.target.value)} className="rounded-lg border border-slate-200 px-3 py-2 text-sm md:col-span-2">
                    <option value="">Choisir une candidature éligible</option>
                    {eligibleApplications.map((a) => <option key={a.id} value={a.id}>{a.application_number} · {a.program.code}</option>)}
                  </select>
                  <select value={genMode} onChange={(e) => setGenMode(e.target.value as "BANK_FIRST" | "BANK_ONLY" | "LLM_GENERATED")} className="rounded-lg border border-slate-200 px-3 py-2 text-sm">
                    <option value="BANK_FIRST">Banque + Génération</option>
                    <option value="BANK_ONLY">Banque uniquement</option>
                    <option value="LLM_GENERATED">Généré</option>
                  </select>
                  <input type="number" min="1" max="15" value={totalQ} onChange={(e) => setTotalQ(e.target.value)} className="rounded-lg border border-slate-200 px-3 py-2 text-sm" />
                  <button type="submit" disabled={busy || eligibleApplications.length === 0} className="rounded-lg bg-[#185FA5] px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">
                    Démarrer / Reprendre
                  </button>
                  <label className="flex items-center gap-2 text-xs text-slate-600 md:col-span-5">
                    <input type="checkbox" checked={intUseLlm} onChange={(e) => setIntUseLlm(e.target.checked)} />
                    Utiliser Ollama local (gemma2:latest) pour la génération de questions
                  </label>
                </form>

                {activeSession && (
                  <section className="rounded-2xl border border-slate-200 bg-white p-6 space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <h3 className="font-bold text-[#042C53]">Session {activeSession.session.session_number} ({activeSession.session.program_code})</h3>
                        <p className="text-xs text-slate-500">Progression : {activeSession.session.answered_questions}/{activeSession.session.total_questions} ({activeSession.session.progress_percent} %) — {activeSession.session.status_label}</p>
                      </div>
                      <div className="flex gap-2">
                        {activeSession.session.status === "IN_PROGRESS" && (
                          <button type="button" disabled={busy} onClick={() => void runAction(async () => { await cancelInteractiveInterview(token!, activeSession.session.id); setActiveSession(await getInteractiveInterviewDetail(token!, activeSession.session.id)); await refreshAll(); })} className="rounded-lg border border-red-200 px-3 py-1 text-xs text-red-700">Annuler</button>
                        )}
                        {activeSession.session.status === "COMPLETED" && (
                          <button type="button" disabled={busy} onClick={() => void runAction(async () => { setIntReport(await evaluateInteractiveInterview(token!, activeSession.session.id, { use_llm: intUseLlm })); })} className="rounded-lg bg-[#0F6E56] px-4 py-1.5 text-xs font-semibold text-white">Évaluer & Générer le rapport (SA-80)</button>
                        )}
                      </div>
                    </div>

                    {activeSession.current_question && activeSession.session.status === "IN_PROGRESS" && (
                      <div className="rounded-xl bg-[#E6F1FB]/50 p-4 space-y-3">
                        <p className="text-xs font-semibold text-[#185FA5]">Question {activeSession.current_question.question_order}/{activeSession.session.total_questions} · {activeSession.current_question.difficulty_label} · {activeSession.current_question.question_type_label}</p>
                        <p className="text-base font-medium text-[#042C53]">{activeSession.current_question.question_text}</p>
                        <textarea value={answerText} onChange={(e) => setAnswerText(e.target.value)} rows={3} placeholder="Saisissez votre réponse..." className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm" />
                        <div className="flex gap-2">
                          <button type="button" disabled={busy || !answerText.trim()} onClick={() => void handleSendInterviewAnswer(false)} className="rounded-lg bg-[#185FA5] px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">Envoyer la réponse</button>
                          <button type="button" disabled={busy} onClick={() => void handleSendInterviewAnswer(true)} className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm text-slate-700">Passer</button>
                        </div>
                      </div>
                    )}
                  </section>
                )}

                {intReport && (
                  <section className="rounded-2xl border border-[#0F6E56]/30 bg-white p-6 space-y-4">
                    <h3 className="text-lg font-bold text-[#042C53]">Rapport d&apos;évaluation SA-80 — {intReport.estimated_level_label}</h3>
                    <p className="text-sm text-slate-700">{intReport.summary_text}</p>
                    <div className="grid gap-3 sm:grid-cols-3 text-xs">
                      <div className="rounded-lg bg-slate-50 p-3">Score global : <strong>{intReport.overall_score_percent ?? "N/A"} %</strong></div>
                      <div className="rounded-lg bg-slate-50 p-3">Score réponses évaluables : <strong>{intReport.evaluable_score_percent ?? "N/A"} %</strong></div>
                      <div className="rounded-lg bg-slate-50 p-3">Fiabilité : <strong>{intReport.reliability_rate_percent} %</strong></div>
                    </div>
                    {intReport.unreliable_turns.length > 0 && (
                      <div className="rounded-xl bg-amber-50 p-4 text-xs text-amber-900 space-y-1">
                        <p className="font-bold">Réponses impossibles à évaluer de façon fiable :</p>
                        {intReport.unreliable_turns.map((u) => (
                          <p key={u.question_order}>• Question #{u.question_order} ({u.topic || "Général"}) : {u.message}</p>
                        ))}
                      </div>
                    )}
                    <div className="grid gap-4 md:grid-cols-2 text-xs">
                      <div>
                        <p className="font-bold text-[#0F6E56]">Points forts</p>
                        <ul className="mt-1 list-disc pl-4 space-y-1">{intReport.strengths.map((s) => <li key={s}>{s}</li>)}</ul>
                      </div>
                      <div>
                        <p className="font-bold text-red-700">Difficultés identifiées</p>
                        <ul className="mt-1 list-disc pl-4 space-y-1">{intReport.weaknesses.map((w) => <li key={w}>{w}</li>)}</ul>
                      </div>
                    </div>
                  </section>
                )}

                <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-2">
                  <h3 className="font-bold text-[#042C53]">Historique des entretiens interactifs</h3>
                  {intSessions.map((s) => (
                    <div key={s.id} className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2 text-xs">
                      <span><strong>{s.session_number}</strong> ({s.program_code}) — {s.answered_questions}/{s.total_questions} · {s.status_label}</span>
                      <div className="flex gap-2">
                        <button type="button" onClick={() => void runAction(async () => { setActiveSession(await getInteractiveInterviewDetail(token!, s.id)); try { setIntReport(await getInterviewEvaluationReport(token!, s.id)); } catch { setIntReport(null); } })} className="font-semibold text-[#185FA5]">Ouvrir</button>
                      </div>
                    </div>
                  ))}
                  {intSessions.length === 0 && <p className="text-xs text-slate-500">Aucun entretien interactif démarré.</p>}
                </section>
              </div>
            )}
          </>
        )}
      </main>
    </div>
  );
}
