"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import SiteHeader from "@/components/SiteHeader";
import { useAuth } from "@/context/AuthContext";
import {
  AgentToolConfig,
  Application,
  createInterview,
  createInterviewSlot,
  createProgram,
  createProgramCourse,
  createProgramCriterion,
  createProgramQuestion,
  decideEquivalenceDossier,
  deleteCriterion,
  deleteInterviewSlot,
  deleteProgramCourse,
  deleteQuestion,
  EquivalenceDossierSummary,
  evaluateInteractiveInterview,
  getAgentConfig,
  getAllInterviews,
  getApplications,
  getInstitutions,
  getInterviewBankSummary,
  getInterviewEvaluationReport,
  getProgramCourses,
  getPrograms,
  importProgramCourses,
  Institution,
  InteractiveInterviewSessionSummary,
  InterviewBankSummary,
  InterviewCriterion,
  InterviewEvaluationReport,
  InterviewModality,
  InterviewQuestion,
  InterviewSlot,
  listInteractiveInterviewsForReview,
  listInterviewEvaluationReports,
  listInterviewSlots,
  listProgramCriteria,
  listProgramQuestions,
  listReviewEquivalenceDossiers,
  Program,
  ProgramCourse,
  ReviewApplicationStatus,
  reviewInterviewEvaluationReport,
  updateAgentConfig,
  updateApplicationStatus,
} from "@/lib/api";

const ADMIN_ROLES = ["administrateur", "responsable"];
type AdminTab = "catalog" | "admissions" | "equivalences" | "bank" | "reports" | "agent";

function localDateAfter(days: number): string {
  const date = new Date();
  date.setDate(date.getDate() + days);
  date.setMinutes(date.getMinutes() - date.getTimezoneOffset());
  return date.toISOString().slice(0, 16);
}

export default function AdminPage() {
  const { user, token, loading: authLoading } = useAuth();
  const [tab, setTab] = useState<AdminTab>("admissions");

  const [institutions, setInstitutions] = useState<Institution[]>([]);
  const [programs, setPrograms] = useState<Program[]>([]);
  const [applications, setApplications] = useState<Application[]>([]);
  const [slots, setSlots] = useState<InterviewSlot[]>([]);
  const [interviews, setInterviews] = useState<InterviewSlot[]>([]);
  const [eqDossiers, setEqDossiers] = useState<EquivalenceDossierSummary[]>([]);
  const [intSessions, setIntSessions] = useState<InteractiveInterviewSessionSummary[]>([]);
  const [evalReports, setEvalReports] = useState<InterviewEvaluationReport[]>([]);
  const [agentTools, setAgentTools] = useState<AgentToolConfig[]>([]);

  const [selectedProgramId, setSelectedProgramId] = useState("");
  const [programCourses, setProgramCourses] = useState<ProgramCourse[]>([]);
  const [bankSummary, setBankSummary] = useState<InterviewBankSummary | null>(null);
  const [criteria, setCriteria] = useState<InterviewCriterion[]>([]);
  const [questions, setQuestions] = useState<InterviewQuestion[]>([]);
  const [activeReport, setActiveReport] = useState<InterviewEvaluationReport | null>(null);

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Program creation
  const [progSchool, setProgSchool] = useState("IIT");
  const [progCycle, setProgCycle] = useState("Licence");
  const [progName, setProgName] = useState("");
  const [progCode, setProgCode] = useState("");
  const [progYears, setProgYears] = useState("3");
  const [progDesc, setProgDesc] = useState("");

  // Course creation / syllabus import
  const [courseCode, setCourseCode] = useState("");
  const [courseTitle, setCourseTitle] = useState("");
  const [courseCredits, setCourseCredits] = useState("5");
  const [courseHours, setCourseHours] = useState("40");
  const [syllabusFile, setSyllabusFile] = useState<File | null>(null);

  // Slots & interviews
  const [slotDate, setSlotDate] = useState(() => localDateAfter(2));
  const [slotDuration, setSlotDuration] = useState("30");
  const [slotModality, setSlotModality] = useState<InterviewModality>("ONLINE");
  const [slotLocation, setSlotLocation] = useState("");
  const [directDates, setDirectDates] = useState<Record<number, string>>({});

  // Equivalence decision comments
  const [eqComments, setEqComments] = useState<Record<number, string>>({});

  // Question bank forms
  const [critCode, setCritCode] = useState("");
  const [critName, setCritName] = useState("");
  const [critMax, setCritMax] = useState("10");
  const [critWeight, setCritWeight] = useState("1");
  const [qTopic, setQTopic] = useState("");
  const [qText, setQText] = useState("");
  const [qRef, setQRef] = useState("");
  const [qKeyPoints, setQKeyPoints] = useState("");
  const [qDiff, setQDiff] = useState("MEDIUM");
  const [qType, setQType] = useState("TECHNICAL");

  // Evaluation review
  const [reviewComment, setReviewComment] = useState("");

  const userSchoolScope =
    user?.role === "responsable" && user.institution_id
      ? institutions.find((i) => i.id === user.institution_id)?.code
      : undefined;

  const refreshAll = useCallback(async () => {
    if (!token || !user || !ADMIN_ROLES.includes(user.role)) return;
    const instList = await getInstitutions();
    setInstitutions(instList);
    const scope =
      user.role === "responsable" && user.institution_id
        ? instList.find((i) => i.id === user.institution_id)?.code
        : undefined;
    if (scope) setProgSchool(scope);

    const [progs, apps, availSlots, allInts, reviewEq, sessions, reports, tools] = await Promise.all([
      getPrograms(scope, undefined, undefined, token),
      getApplications(token),
      listInterviewSlots(token, { availableOnly: false }),
      getAllInterviews(token),
      listReviewEquivalenceDossiers(token),
      listInteractiveInterviewsForReview(token),
      listInterviewEvaluationReports(token),
      getAgentConfig(token),
    ]);

    setPrograms(progs);
    setApplications(apps);
    setSlots(availSlots);
    setInterviews(allInts);
    setEqDossiers(reviewEq);
    setIntSessions(sessions);
    setEvalReports(reports);
    setAgentTools(tools);
    if (progs.length > 0) {
      setSelectedProgramId((cur) => cur || String(progs[0].id));
    }
  }, [token, user]);

  useEffect(() => {
    if (!token || !user || !ADMIN_ROLES.includes(user.role)) return;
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
  }, [token, user, refreshAll]);

  const loadProgramDetails = useCallback(async () => {
    if (!token || !selectedProgramId) return;
    const pid = Number(selectedProgramId);
    const [courses, summary, crits, qs] = await Promise.all([
      getProgramCourses(pid),
      getInterviewBankSummary(token, pid),
      listProgramCriteria(token, pid),
      listProgramQuestions(token, pid),
    ]);
    setProgramCourses(courses);
    setBankSummary(summary);
    setCriteria(crits);
    setQuestions(qs);
  }, [token, selectedProgramId]);

  useEffect(() => {
    if (!token || !selectedProgramId) return;
    let active = true;
    void (async () => {
      try {
        await loadProgramDetails();
      } catch {
        if (active) {
          setProgramCourses([]);
          setBankSummary(null);
        }
      }
    })();
    return () => {
      active = false;
    };
  }, [token, selectedProgramId, loadProgramDetails]);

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

  async function handleCreateProgram(e: FormEvent) {
    e.preventDefault();
    if (!token) return;
    await runAction(async () => {
      await createProgram(token, {
        school: userSchoolScope || progSchool,
        cycle: progCycle,
        name: progName,
        code: progCode || undefined,
        duration_years: Number(progYears),
        description: progDesc || undefined,
      });
      setProgName("");
      setProgCode("");
      setProgDesc("");
      await refreshAll();
      setNotice("Formation créée.");
    });
  }

  async function handleAddCourse(e: FormEvent) {
    e.preventDefault();
    if (!token || !selectedProgramId) return;
    await runAction(async () => {
      await createProgramCourse(token, Number(selectedProgramId), {
        code: courseCode || undefined,
        title: courseTitle,
        credits: courseCredits ? Number(courseCredits) : undefined,
        hours_total: courseHours ? Number(courseHours) : undefined,
      });
      setCourseCode("");
      setCourseTitle("");
      await loadProgramDetails();
      setNotice("Matière officielle ajoutée.");
    });
  }

  async function handleImportSyllabus(e: FormEvent) {
    e.preventDefault();
    if (!token || !selectedProgramId || !syllabusFile) return;
    await runAction(async () => {
      const res = await importProgramCourses(token, Number(selectedProgramId), syllabusFile, false);
      setSyllabusFile(null);
      await loadProgramDetails();
      setNotice(`${res.imported_count} matière(s) importée(s) depuis la maquette.`);
    });
  }

  async function handleCreateSlot(e: FormEvent) {
    e.preventDefault();
    if (!token) return;
    await runAction(async () => {
      await createInterviewSlot(token, {
        scheduled_at: new Date(slotDate).toISOString(),
        duration_minutes: Number(slotDuration),
        modality: slotModality,
        location_or_link: slotLocation || undefined,
        institution_id: user?.institution_id ?? undefined,
      });
      setSlotLocation("");
      await refreshAll();
      setNotice("Créneau d'entretien ajouté.");
    });
  }

  async function handleCreateCriterion(e: FormEvent) {
    e.preventDefault();
    if (!token || !selectedProgramId) return;
    await runAction(async () => {
      await createProgramCriterion(token, Number(selectedProgramId), {
        code: critCode || undefined,
        name: critName,
        max_score: Number(critMax),
        weight: Number(critWeight),
      });
      setCritCode("");
      setCritName("");
      await loadProgramDetails();
      setNotice("Critère d'évaluation ajouté.");
    });
  }

  async function handleCreateQuestion(e: FormEvent) {
    e.preventDefault();
    if (!token || !selectedProgramId) return;
    await runAction(async () => {
      await createProgramQuestion(token, Number(selectedProgramId), {
        topic: qTopic || undefined,
        question_text: qText,
        reference_answer: qRef,
        key_points: qKeyPoints.split(";").map((s) => s.trim()).filter(Boolean),
        difficulty: qDiff,
        question_type: qType,
        criterion_ids: criteria.filter((c) => c.is_active).map((c) => c.id),
      });
      setQTopic("");
      setQText("");
      setQRef("");
      setQKeyPoints("");
      await loadProgramDetails();
      setNotice("Question ajoutée à la banque.");
    });
  }

  return (
    <div className="min-h-screen bg-[#F8FAFC] text-slate-900">
      <SiteHeader />
      <main className="mx-auto max-w-7xl space-y-6 px-6 py-8">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <p className="text-sm font-semibold text-[#0F6E56]">
              Gestion SmartCampus {userSchoolScope ? `· ${userSchoolScope}` : ""}
            </p>
            <h1 className="mt-1 text-3xl font-bold text-[#042C53]">Espace administration</h1>
          </div>
          {programs.length > 0 && (
            <label className="text-xs font-medium text-slate-600">
              Formation sélectionnée :
              <select
                value={selectedProgramId}
                onChange={(e) => setSelectedProgramId(e.target.value)}
                className="ml-2 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm text-slate-900"
              >
                {programs.map((p) => (
                  <option key={p.id} value={p.id}>{p.school} · {p.code} — {p.name}</option>
                ))}
              </select>
            </label>
          )}
        </div>

        {authLoading ? (
          <p className="text-sm text-slate-600">Vérification des autorisations...</p>
        ) : !user || !ADMIN_ROLES.includes(user.role) ? (
          <p className="rounded-xl border border-slate-200 bg-white p-5 text-sm text-slate-700">
            Cette page est réservée aux rôles Responsable et Administrateur.
          </p>
        ) : (
          <>
            <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
              {(
                [
                  ["admissions", "Candidatures & Créneaux (SA-74/75)"],
                  ["equivalences", "Équivalences à examiner (SA-72)"],
                  ["bank", "Banque d'entretien (SA-78)"],
                  ["reports", "Rapports d'entretien (SA-80)"],
                  ["catalog", "Formations & Matières (SA-71)"],
                  ["agent", "Outils Agent (SA-67)"],
                ] as const
              ).map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setTab(key)}
                  className={`rounded-lg px-3.5 py-2 text-xs font-semibold transition ${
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

            {/* 1. CANDIDATURES & CRÉNEAUX D'ENTRETIEN */}
            {tab === "admissions" && (
              <div className="space-y-6">
                <section className="space-y-3">
                  <h2 className="text-lg font-bold text-[#042C53]">Candidatures reçues ({applications.length})</h2>
                  {applications.map((app) => (
                    <article key={app.id} className="grid gap-3 rounded-xl border border-slate-200 bg-white p-4 lg:grid-cols-[1fr_auto]">
                      <div>
                        <p className="text-xs font-semibold text-[#0F6E56]">{app.application_number} · {app.status_label}</p>
                        <h3 className="font-bold text-[#042C53]">{app.program.name_fr} ({app.program.code})</h3>
                        <p className="text-xs text-slate-600">{app.candidate.first_name} {app.candidate.last_name} ({app.candidate.email}) · Bac {app.candidate.bac_type || "—"} ({app.candidate.bac_average ?? "—"}/20)</p>
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        <select
                          value={app.status}
                          onChange={(e) => void runAction(async () => {
                            await updateApplicationStatus(token!, app.id, e.target.value as ReviewApplicationStatus);
                            await refreshAll();
                          })}
                          className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
                        >
                          {app.status === "SUBMITTED" && <option value="SUBMITTED" disabled>Soumise</option>}
                          <option value="UNDER_REVIEW">En examen</option>
                          <option value="INTERVIEW_REQUIRED">Entretien requis</option>
                          <option value="ACCEPTED">Acceptée</option>
                          <option value="REJECTED">Refusée</option>
                          <option value="WAITLISTED">Liste d&apos;attente</option>
                        </select>
                        <input
                          type="datetime-local"
                          value={directDates[app.id] || localDateAfter(3)}
                          onChange={(e) => setDirectDates({ ...directDates, [app.id]: e.target.value })}
                          className="rounded-lg border border-slate-200 px-2 py-1.5 text-xs"
                        />
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void runAction(async () => {
                            await createInterview(token!, {
                              application_id: app.id,
                              scheduled_at: new Date(directDates[app.id] || localDateAfter(3)).toISOString(),
                              modality: "ONLINE",
                            });
                            await refreshAll();
                            setNotice(`Entretien planifié pour ${app.application_number}.`);
                          })}
                          className="rounded-lg bg-[#0F6E56] px-3 py-1.5 text-xs font-semibold text-white"
                        >
                          Planifier entretien
                        </button>
                      </div>
                    </article>
                  ))}
                  {applications.length === 0 && <p className="rounded-xl bg-white p-4 text-sm text-slate-500">Aucune candidature soumise.</p>}
                </section>

                <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4">
                  <h2 className="text-lg font-bold text-[#042C53]">Créneaux disponibles ({slots.length}) & Entretiens ({interviews.length})</h2>
                  <form onSubmit={handleCreateSlot} className="grid gap-2 sm:grid-cols-5">
                    <input type="datetime-local" required value={slotDate} onChange={(e) => setSlotDate(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs" />
                    <input type="number" min="10" max="180" value={slotDuration} onChange={(e) => setSlotDuration(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs" />
                    <select value={slotModality} onChange={(e) => setSlotModality(e.target.value as InterviewModality)} className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs">
                      <option value="ONLINE">En ligne</option>
                      <option value="PRESENTIAL">Présentiel</option>
                    </select>
                    <input value={slotLocation} onChange={(e) => setSlotLocation(e.target.value)} placeholder="Salle ou lien" className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs" />
                    <button type="submit" disabled={busy} className="rounded-lg bg-[#185FA5] px-3 py-1.5 text-xs font-semibold text-white">+ Créneau</button>
                  </form>
                  <div className="space-y-1.5 text-xs">
                    {slots.map((s) => (
                      <div key={s.id} className="flex items-center justify-between rounded-lg border border-slate-100 px-3 py-2">
                        <span><strong>#{s.id}</strong> · {new Date(s.scheduled_at).toLocaleString("fr-FR")} ({s.modality}, {s.duration_minutes} min) — <strong>{s.status_label}</strong> {s.application_number ? `· ${s.application_number}` : ""}</span>
                        {!s.is_reserved && (
                          <button type="button" onClick={() => void runAction(async () => { await deleteInterviewSlot(token!, s.id); await refreshAll(); })} className="text-red-600">Supprimer</button>
                        )}
                      </div>
                    ))}
                  </div>
                </section>
              </div>
            )}

            {/* 2. RÉVISION ÉQUIVALENCES (SA-72) */}
            {tab === "equivalences" && (
              <section className="space-y-3">
                <h2 className="text-lg font-bold text-[#042C53]">Dossiers d&apos;équivalence à examiner ({eqDossiers.length})</h2>
                {eqDossiers.map((d) => (
                  <article key={d.id} className="rounded-xl border border-slate-200 bg-white p-4 space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <p className="text-xs font-semibold text-[#0F6E56]">{d.dossier_number} · {d.status}</p>
                        <h3 className="font-bold text-[#042C53]">{d.target_program_name} ({d.target_program_code})</h3>
                        <p className="text-xs text-slate-600">{d.previous_institution || "—"} · {d.previous_diploma || "—"} ({d.courses_count} matières)</p>
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        <input
                          value={eqComments[d.id] || ""}
                          onChange={(e) => setEqComments({ ...eqComments, [d.id]: e.target.value })}
                          placeholder="Commentaire de décision"
                          className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
                        />
                        <button type="button" disabled={busy} onClick={() => void runAction(async () => { await decideEquivalenceDossier(token!, d.id, "APPROVED", eqComments[d.id]); await refreshAll(); setNotice(`${d.dossier_number} validé.`); })} className="rounded-lg bg-[#0F6E56] px-3 py-1.5 text-xs font-semibold text-white">Valider</button>
                        <button type="button" disabled={busy} onClick={() => void runAction(async () => { await decideEquivalenceDossier(token!, d.id, "REJECTED", eqComments[d.id] || "Éléments insuffisants"); await refreshAll(); setNotice(`${d.dossier_number} refusé.`); })} className="rounded-lg bg-red-600 px-3 py-1.5 text-xs font-semibold text-white">Refuser</button>
                      </div>
                    </div>
                  </article>
                ))}
                {eqDossiers.length === 0 && <p className="rounded-xl bg-white p-4 text-sm text-slate-500">Aucun dossier d&apos;équivalence à examiner.</p>}
              </section>
            )}

            {/* 3. BANQUE D'ENTRETIEN (SA-78) */}
            {tab === "bank" && (
              <div className="space-y-6">
                {bankSummary && (
                  <div className="rounded-xl border border-slate-200 bg-white p-4 text-sm flex flex-wrap justify-between gap-2">
                    <span><strong>{bankSummary.program_code}</strong> · {bankSummary.active_criteria} critère(s) actif(s) · {bankSummary.active_questions} question(s) active(s)</span>
                    <span className={bankSummary.is_ready_for_interview ? "font-semibold text-[#0F6E56]" : "font-semibold text-amber-700"}>
                      {bankSummary.is_ready_for_interview ? "Prête pour les entretiens" : "Incomplète (ajoutez critère + question)"}
                    </span>
                  </div>
                )}

                <div className="grid gap-6 lg:grid-cols-2">
                  <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4">
                    <h2 className="font-bold text-[#042C53]">Critères d&apos;évaluation</h2>
                    <form onSubmit={handleCreateCriterion} className="grid gap-2 sm:grid-cols-4">
                      <input value={critCode} onChange={(e) => setCritCode(e.target.value)} placeholder="Code" className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs" />
                      <input required value={critName} onChange={(e) => setCritName(e.target.value)} placeholder="Nom critère *" className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs sm:col-span-2" />
                      <input type="number" step="0.5" value={critMax} onChange={(e) => setCritMax(e.target.value)} placeholder="Barème" className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs" />
                      <input type="number" step="0.5" value={critWeight} onChange={(e) => setCritWeight(e.target.value)} placeholder="Poids" className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs" />
                      <button type="submit" disabled={busy || !selectedProgramId} className="rounded-lg bg-[#185FA5] px-3 py-1.5 text-xs font-semibold text-white sm:col-span-3">+ Ajouter critère</button>
                    </form>
                    <div className="space-y-1.5 text-xs">
                      {criteria.map((c) => (
                        <div key={c.id} className="flex items-center justify-between rounded-lg border border-slate-100 px-3 py-2">
                          <span><strong>{c.code || "—"}</strong> · {c.name} ({c.max_score} pts, poids {c.weight})</span>
                          <button type="button" onClick={() => void runAction(async () => { await deleteCriterion(token!, c.id); await loadProgramDetails(); })} className="text-red-600">✕</button>
                        </div>
                      ))}
                    </div>
                  </section>

                  <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4">
                    <h2 className="font-bold text-[#042C53]">Questions & Réponses de référence</h2>
                    <form onSubmit={handleCreateQuestion} className="space-y-2">
                      <div className="grid gap-2 sm:grid-cols-3">
                        <input value={qTopic} onChange={(e) => setQTopic(e.target.value)} placeholder="Thème" className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs" />
                        <select value={qDiff} onChange={(e) => setQDiff(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs">
                          <option value="EASY">Facile</option>
                          <option value="MEDIUM">Moyen</option>
                          <option value="HARD">Difficile</option>
                        </select>
                        <select value={qType} onChange={(e) => setQType(e.target.value)} className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs">
                          <option value="TECHNICAL">Technique</option>
                          <option value="MOTIVATION">Motivation</option>
                          <option value="CASE_STUDY">Étude de cas</option>
                          <option value="GENERAL">Général</option>
                        </select>
                      </div>
                      <textarea required rows={2} value={qText} onChange={(e) => setQText(e.target.value)} placeholder="Énoncé de la question *" className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs" />
                      <textarea required rows={2} value={qRef} onChange={(e) => setQRef(e.target.value)} placeholder="Réponse de référence *" className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs" />
                      <input value={qKeyPoints} onChange={(e) => setQKeyPoints(e.target.value)} placeholder="Points clés séparés par ;" className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs" />
                      <button type="submit" disabled={busy || !selectedProgramId} className="rounded-lg bg-[#0F6E56] px-4 py-1.5 text-xs font-semibold text-white">+ Ajouter question</button>
                    </form>
                    <div className="space-y-1.5 text-xs max-h-72 overflow-y-auto">
                      {questions.map((q) => (
                        <div key={q.id} className="rounded-lg border border-slate-100 p-2.5 space-y-1">
                          <div className="flex justify-between gap-2">
                            <span className="font-semibold text-[#042C53]">[{q.difficulty_label} · {q.question_type_label}] {q.topic || "Général"}</span>
                            <button type="button" onClick={() => void runAction(async () => { await deleteQuestion(token!, q.id); await loadProgramDetails(); })} className="text-red-600">✕</button>
                          </div>
                          <p>{q.question_text}</p>
                        </div>
                      ))}
                    </div>
                  </section>
                </div>
              </div>
            )}

            {/* 4. RAPPORTS D'ENTRETIEN (SA-80) */}
            {tab === "reports" && (
              <div className="space-y-6">
                <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-3">
                  <h2 className="font-bold text-[#042C53]">Sessions d&apos;entretien & Évaluation SA-80</h2>
                  {intSessions.map((s) => (
                    <div key={s.id} className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2 text-xs">
                      <span><strong>{s.session_number}</strong> · {s.application_number} ({s.program_code}) — {s.status_label} ({s.answered_questions}/{s.total_questions})</span>
                      <div className="flex gap-2">
                        {s.status === "COMPLETED" && (
                          <button type="button" disabled={busy} onClick={() => void runAction(async () => { setActiveReport(await evaluateInteractiveInterview(token!, s.id)); await refreshAll(); })} className="rounded-md bg-[#185FA5] px-2.5 py-1 font-semibold text-white">Évaluer</button>
                        )}
                        <button type="button" onClick={() => void runAction(async () => { setActiveReport(await getInterviewEvaluationReport(token!, s.id)); })} className="font-semibold text-[#0F6E56]">Voir rapport</button>
                      </div>
                    </div>
                  ))}
                  {intSessions.length === 0 && <p className="text-xs text-slate-500">Aucune session enregistrée ({evalReports.length} rapport(s)).</p>}
                </section>

                {activeReport && (
                  <section className="rounded-2xl border border-[#185FA5]/30 bg-white p-6 space-y-4">
                    <div className="flex flex-wrap justify-between gap-2">
                      <h3 className="text-lg font-bold text-[#042C53]">Rapport {activeReport.session_number} — {activeReport.estimated_level_label}</h3>
                      <span className="rounded-full bg-[#E6F1FB] px-3 py-1 text-xs font-semibold text-[#185FA5]">{activeReport.status_label}</span>
                    </div>
                    <p className="text-sm text-slate-700">{activeReport.summary_text}</p>
                    {activeReport.unreliable_turns.length > 0 && (
                      <div className="rounded-lg bg-amber-50 p-3 text-xs text-amber-900">
                        {activeReport.unreliable_turns.map((u) => <p key={u.question_order}>• Q#{u.question_order} : {u.message}</p>)}
                      </div>
                    )}
                    <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-slate-100">
                      <input value={reviewComment} onChange={(e) => setReviewComment(e.target.value)} placeholder="Commentaire du jury..." className="flex-1 rounded-lg border border-slate-200 px-3 py-1.5 text-xs" />
                      <button type="button" disabled={busy} onClick={() => void runAction(async () => { setActiveReport(await reviewInterviewEvaluationReport(token!, activeReport.session_id, "VALIDATED", reviewComment)); await refreshAll(); setNotice("Rapport validé."); })} className="rounded-lg bg-[#0F6E56] px-3 py-1.5 text-xs font-semibold text-white">Valider</button>
                      <button type="button" disabled={busy} onClick={() => void runAction(async () => { setActiveReport(await reviewInterviewEvaluationReport(token!, activeReport.session_id, "NEEDS_COMPLEMENT", reviewComment)); await refreshAll(); })} className="rounded-lg border border-amber-400 px-3 py-1.5 text-xs font-semibold text-amber-800">Complément requis</button>
                    </div>
                  </section>
                )}
              </div>
            )}

            {/* 5. FORMATIONS & MATIÈRES (SA-20 / SA-71) */}
            {tab === "catalog" && (
              <div className="space-y-6">
                <form onSubmit={handleCreateProgram} className="grid gap-3 rounded-2xl border border-slate-200 bg-white p-5 sm:grid-cols-3">
                  <h2 className="font-bold text-[#042C53] sm:col-span-3">Ajouter une formation</h2>
                  <select disabled={Boolean(userSchoolScope)} value={userSchoolScope || progSchool} onChange={(e) => setProgSchool(e.target.value)} className="rounded-lg border border-slate-200 px-3 py-2 text-sm disabled:bg-slate-100">
                    {(institutions.length > 0 ? institutions.map((i) => i.code) : ["IIT", "ISB"]).map((code) => <option key={code}>{code}</option>)}
                  </select>
                  <select value={progCycle} onChange={(e) => setProgCycle(e.target.value)} className="rounded-lg border border-slate-200 px-3 py-2 text-sm">
                    <option value="LICENCE">Licence</option>
                    <option value="PREPA">Prépa</option>
                    <option value="INGENIEUR">Ingénieur</option>
                    <option value="AUTRE">Master / Autre</option>
                  </select>
                  <input value={progCode} onChange={(e) => setProgCode(e.target.value)} placeholder="Code (ex: GLID)" className="rounded-lg border border-slate-200 px-3 py-2 text-sm" />
                  <input required value={progName} onChange={(e) => setProgName(e.target.value)} placeholder="Intitulé de la formation *" className="rounded-lg border border-slate-200 px-3 py-2 text-sm sm:col-span-2" />
                  <input type="number" min="1" max="8" value={progYears} onChange={(e) => setProgYears(e.target.value)} className="rounded-lg border border-slate-200 px-3 py-2 text-sm" />
                  <input value={progDesc} onChange={(e) => setProgDesc(e.target.value)} placeholder="Description" className="rounded-lg border border-slate-200 px-3 py-2 text-sm sm:col-span-2" />
                  <button type="submit" disabled={busy} className="rounded-lg bg-[#185FA5] px-4 py-2 text-sm font-semibold text-white">Créer</button>
                </form>

                <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-4">
                  <h2 className="font-bold text-[#042C53]">Matières officielles ({programCourses.length}) — {programs.find((p) => String(p.id) === selectedProgramId)?.code}</h2>
                  <form onSubmit={handleAddCourse} className="grid gap-2 sm:grid-cols-6">
                    <input value={courseCode} onChange={(e) => setCourseCode(e.target.value)} placeholder="Code" className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs" />
                    <input required value={courseTitle} onChange={(e) => setCourseTitle(e.target.value)} placeholder="Intitulé matière *" className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs sm:col-span-2" />
                    <input type="number" step="0.5" value={courseCredits} onChange={(e) => setCourseCredits(e.target.value)} placeholder="Crédits" className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs" />
                    <input type="number" step="0.5" value={courseHours} onChange={(e) => setCourseHours(e.target.value)} placeholder="VH (h)" className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs" />
                    <button type="submit" disabled={busy} className="rounded-lg bg-[#0F6E56] px-3 py-1.5 text-xs font-semibold text-white">+ Matière</button>
                  </form>
                  <form onSubmit={handleImportSyllabus} className="flex flex-wrap items-center gap-2 rounded-xl bg-slate-50 p-3">
                    <input type="file" accept=".pdf,.docx" onChange={(e) => setSyllabusFile(e.target.files?.[0] || null)} className="text-xs" />
                    <button type="submit" disabled={busy || !syllabusFile} className="rounded-lg bg-[#185FA5] px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-50">Importer maquette PDF/DOCX</button>
                  </form>
                  <div className="space-y-1 text-xs">
                    {programCourses.map((c) => (
                      <div key={c.id} className="flex justify-between rounded-lg border border-slate-100 px-3 py-2">
                        <span><strong>{c.code || "—"}</strong> · {c.title} ({c.credits ?? "?"} ECTS, {c.hours_total ?? "?"}h)</span>
                        <button type="button" onClick={() => void runAction(async () => { await deleteProgramCourse(token!, c.program_id, c.id); await loadProgramDetails(); })} className="text-red-600">✕</button>
                      </div>
                    ))}
                  </div>
                </section>
              </div>
            )}

            {/* 6. OUTILS AGENT (SA-67) */}
            {tab === "agent" && (
              <section className="rounded-2xl border border-slate-200 bg-white p-5 space-y-3">
                <h2 className="font-bold text-[#042C53]">Configuration des outils de l&apos;agent IA (SA-67)</h2>
                <div className="space-y-2 text-xs">
                  {agentTools.map((t) => (
                    <div key={t.tool_name} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-100 p-3">
                      <div>
                        <p className="font-bold text-[#042C53]">{t.tool_name} <span className="font-normal text-slate-500">({t.allowed_roles.join(", ")})</span></p>
                        <p className="text-slate-600">{t.description}</p>
                      </div>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void runAction(async () => {
                          const updated = await updateAgentConfig(token!, [{ tool_name: t.tool_name, is_enabled: !t.is_enabled }]);
                          setAgentTools(updated);
                        })}
                        className={`rounded-lg px-3 py-1.5 font-semibold text-white ${t.is_enabled ? "bg-[#0F6E56]" : "bg-slate-400"}`}
                      >
                        {t.is_enabled ? "Activé" : "Désactivé"}
                      </button>
                    </div>
                  ))}
                </div>
              </section>
            )}
          </>
        )}
      </main>
    </div>
  );
}
