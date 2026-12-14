"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { getInstitutions, getPrograms, Institution, Program } from "@/lib/api";

export default function ProgramCatalog() {
  const [institutions, setInstitutions] = useState<Institution[]>([]);
  const [programs, setPrograms] = useState<Program[]>([]);
  const [schoolFilter, setSchoolFilter] = useState<string>("");
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    getInstitutions()
      .then((list) => {
        if (active) setInstitutions(list);
      })
      .catch(() => {
        // Silent fallback: programs endpoint still filters even if institutions list fails.
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    let active = true;
    getPrograms(schoolFilter || undefined, undefined, search.trim() || undefined)
      .then((data) => {
        if (active) {
          setPrograms(data);
          setError("");
        }
      })
      .catch(() => {
        if (active) {
          setError("Impossible de charger le catalogue. Vérifie que FastAPI tourne.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [schoolFilter, search]);

  const schoolCodes = institutions.length > 0 ? institutions.map((i) => i.code) : ["IIT", "ISB"];

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-[#042C53]">Catalogue des Formations</h2>
          <p className="text-sm text-slate-500">
            Programmes officiels {schoolCodes.join(" & ")} (Sfax)
          </p>
        </div>

        <div className="flex flex-wrap gap-2">
          {["", ...schoolCodes].map((school) => (
            <button
              key={school || "ALL"}
              onClick={() => {
                setLoading(true);
                setSchoolFilter(school);
              }}
              className={`rounded-lg px-4 py-1.5 text-sm font-medium transition ${
                schoolFilter === school
                  ? "bg-[#185FA5] text-white"
                  : "border border-slate-200 bg-white text-slate-700 hover:bg-slate-50"
              }`}
            >
              {school === "" ? "Toutes" : school}
            </button>
          ))}
        </div>
      </div>

      <label className="block">
        <span className="sr-only">Rechercher une formation</span>
        <input
          type="search"
          value={search}
          onChange={(event) => {
            setLoading(true);
            setSearch(event.target.value);
          }}
          placeholder="Rechercher par code, intitulé, mot-clé..."
          className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm focus:border-[#185FA5] focus:outline-none"
        />
      </label>

      {loading && <p className="text-sm text-slate-500">Chargement des formations...</p>}
      {error && <p className="rounded-lg bg-red-50 p-3 text-sm text-red-600">{error}</p>}

      {!loading && !error && (
        <div className="grid gap-4 sm:grid-cols-2">
          {programs.map((p) => (
            <div
              key={p.id}
              className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-5 shadow-sm transition hover:shadow-md"
            >
              <div>
                <div className="mb-2 flex items-center justify-between gap-2">
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                      p.school === "IIT"
                        ? "bg-[#E6F1FB] text-[#185FA5]"
                        : "bg-[#E1F5EE] text-[#0F6E56]"
                    }`}
                  >
                    {p.school} • {p.cycle} • {p.code}
                  </span>
                  <span className="text-sm font-bold text-[#042C53]">
                    {p.tuition_fee_tnd > 0 ? `${p.tuition_fee_tnd.toLocaleString()} TND/an` : "Tarif N/C"}
                  </span>
                </div>

                <h3 className="text-base font-semibold text-slate-900">{p.name}</h3>
                {p.description && <p className="mt-1.5 text-sm text-slate-600">{p.description}</p>}
              </div>

              <div className="mt-3 space-y-2 border-t border-slate-100 pt-3 text-xs text-slate-500">
                <p>
                  <strong className="text-slate-700">Durée :</strong> {p.duration_years} ans
                </p>
                <p>
                  <strong className="text-slate-700">Admission :</strong> {p.admission_conditions}
                </p>
                <div className="pt-1">
                  <Link
                    href="/candidat"
                    className="inline-block font-semibold text-[#185FA5] hover:underline"
                  >
                    Déposer une préinscription / équivalence →
                  </Link>
                </div>
              </div>
            </div>
          ))}
          {programs.length === 0 && (
            <p className="rounded-xl bg-white p-4 text-sm text-slate-500 sm:col-span-2">
              Aucune formation trouvée pour ces critères.
            </p>
          )}
        </div>
      )}
    </section>
  );
}
