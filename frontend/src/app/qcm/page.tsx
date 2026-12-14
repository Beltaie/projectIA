"use client";

import { FormEvent, useState } from "react";
import SiteHeader from "@/components/SiteHeader";
import { useAuth } from "@/context/AuthContext";
import { QCMRecommendation, submitQCM } from "@/lib/api";

type QCMScoreKey =
  | "score_logique_code"
  | "score_business_finance"
  | "score_sante_biologie"
  | "score_creativite_design"
  | "score_ingenierie_meca_civil";

const INTERESTS: { key: QCMScoreKey; label: string }[] = [
  { key: "score_logique_code", label: "Logique et programmation" },
  { key: "score_business_finance", label: "Business et finance" },
  { key: "score_sante_biologie", label: "Santé et biologie" },
  { key: "score_creativite_design", label: "Créativité et design" },
  {
    key: "score_ingenierie_meca_civil",
    label: "Ingénierie mécanique, civile et industrielle",
  },
];

const BAC_SECTIONS = [
  "Maths",
  "Sciences Exp",
  "Info",
  "Eco-Gestion",
  "Technique",
  "Lettres",
];

export default function QCMPage() {
  const { token } = useAuth();
  const [bacSection, setBacSection] = useState("");
  const [bacAverage, setBacAverage] = useState("");
  const [budget, setBudget] = useState("0");
  const [scores, setScores] = useState<Record<QCMScoreKey, number>>({
    score_logique_code: 5,
    score_business_finance: 5,
    score_sante_biologie: 5,
    score_creativite_design: 5,
    score_ingenierie_meca_civil: 5,
  });
  const [recommendations, setRecommendations] = useState<QCMRecommendation[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [submitted, setSubmitted] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setLoading(true);
    setError("");
    setSubmitted(false);
    try {
      const sessionId = localStorage.getItem("smartcampus_session_id") || undefined;
      const result = await submitQCM(
        {
          bac_section: bacSection,
          bac_average: Number(bacAverage),
          ...scores,
          budget_annuel: Number(budget),
          answers: {},
          session_id: sessionId,
        },
        token || undefined,
      );
      setRecommendations(result.recommended_programs);
      setSubmitted(true);
    } catch (submitError: unknown) {
      setError(
        submitError instanceof Error
          ? submitError.message
          : "Impossible d'envoyer le questionnaire.",
      );
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="min-h-screen bg-[#F8FAFC] text-slate-900">
      <SiteHeader />
      <main className="mx-auto max-w-3xl space-y-6 px-6 py-10">
        <div>
          <p className="text-sm font-semibold text-[#0F6E56]">Orientation universitaire</p>
          <h1 className="mt-1 text-3xl font-bold text-[#042C53]">Questionnaire d&apos;orientation</h1>
          <p className="mt-2 text-sm text-slate-600">
            Évaluez vos intérêts et votre budget pour obtenir vos filières les plus compatibles.
          </p>
        </div>

        <form onSubmit={handleSubmit} className="space-y-5 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="space-y-1 text-sm font-medium text-slate-700">
              Section du baccalauréat
              <select
                required
                value={bacSection}
                onChange={(event) => setBacSection(event.target.value)}
                className="w-full rounded-lg border border-slate-200 px-3 py-2"
              >
                <option value="">Choisir une section</option>
                {BAC_SECTIONS.map((section) => (
                  <option key={section} value={section}>{section}</option>
                ))}
              </select>
            </label>
            <label className="space-y-1 text-sm font-medium text-slate-700">
              Moyenne du baccalauréat sur 20
              <input
                required
                type="number"
                min="0"
                max="20"
                step="0.01"
                value={bacAverage}
                onChange={(event) => setBacAverage(event.target.value)}
                className="w-full rounded-lg border border-slate-200 px-3 py-2"
              />
            </label>
          </div>

          <div className="space-y-5">
            <h2 className="text-base font-semibold text-[#042C53]">Vos centres d&apos;intérêt</h2>
            {INTERESTS.map(({ key, label }) => (
              <label key={key} className="block space-y-2 text-sm font-medium text-slate-700">
                <span className="flex items-center justify-between gap-4">
                  <span>{label}</span>
                  <span className="tabular-nums text-[#0F6E56]">{scores[key]}/10</span>
                </span>
                <input
                  type="range"
                  min="1"
                  max="10"
                  step="1"
                  value={scores[key]}
                  onChange={(event) =>
                    setScores((current) => ({ ...current, [key]: Number(event.target.value) }))
                  }
                  className="w-full accent-[#0F6E56]"
                />
              </label>
            ))}
          </div>

          <label className="block space-y-1 text-sm font-medium text-slate-700">
            Budget annuel disponible (TND)
            <input
              required
              type="number"
              min="0"
              step="1"
              value={budget}
              onChange={(event) => setBudget(event.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2"
            />
          </label>

          {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
          <button
            type="submit"
            disabled={loading}
            className="rounded-lg bg-[#185FA5] px-5 py-2.5 text-sm font-semibold text-white hover:bg-[#042C53] disabled:opacity-50"
          >
            {loading ? "Analyse en cours..." : "Afficher mes recommandations"}
          </button>
        </form>

        {submitted && (
          <section aria-live="polite" className="space-y-3">
            <h2 className="text-xl font-bold text-[#042C53]">Formations recommandées</h2>
            {recommendations.length === 0 ? (
              <p className="rounded-lg bg-white p-4 text-sm text-slate-600">
                Aucune recommandation n&apos;est disponible pour le moment.
              </p>
            ) : (
              <div className="space-y-3">
                {recommendations.map((recommendation, index) => (
                  <article key={recommendation.code} className="rounded-xl border border-slate-200 bg-white p-4">
                    <div className="flex items-start justify-between gap-4">
                      <div>
                        <p className="text-xs font-semibold text-[#0F6E56]">
                          #{index + 1} · {recommendation.school}
                        </p>
                        <h3 className="mt-1 font-bold text-[#042C53]">{recommendation.label}</h3>
                      </div>
                      <span className="shrink-0 font-semibold tabular-nums text-[#0F6E56]">
                        {recommendation.score_percent.toFixed(1)}%
                      </span>
                    </div>
                    <div
                      className="mt-3 h-2 overflow-hidden rounded-full bg-slate-100"
                      role="progressbar"
                      aria-label={`Compatibilité ${recommendation.label}`}
                      aria-valuemin={0}
                      aria-valuemax={100}
                      aria-valuenow={recommendation.score_percent}
                    >
                      <div
                        className="h-full rounded-full bg-[#0F6E56] transition-[width]"
                        style={{
                          width: `${Math.min(100, Math.max(0, recommendation.score_percent))}%`,
                        }}
                      />
                    </div>
                  </article>
                ))}
              </div>
            )}
          </section>
        )}
      </main>
    </div>
  );
}
