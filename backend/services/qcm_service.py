"""Orientation QCM par modèle ML (intégration de l'implémentation ML existante).

Le modèle joblib (classifieur entraîné) et son encodeur d'étiquettes sont
chargés une fois au démarrage ; en leur absence (dépendances ou fichiers
manquants) un repli déterministe basé sur le catalogue prend le relais.
"""

import logging
import re
import unicodedata
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import joinedload

from database import SessionLocal
from models.catalog import Program

AI_MODELS_DIR = Path(__file__).resolve().parents[1] / "ai_models"
MODEL_FEATURES = [
    "bac_section",
    "moyenne_bac",
    "score_logique_code",
    "score_business_finance",
    "score_sante_biologie",
    "score_creativite_design",
    "score_ingenierie_meca_civil",
    "budget_annuel",
]
FALLBACK_SCORE = 5
logger = logging.getLogger(__name__)

try:
    import joblib
except Exception:  # pragma: no cover - dépendance optionnelle
    joblib = None
    logger.exception("Could not import joblib; QCM will use the program fallback")

try:
    import pandas as pd
except Exception:  # pragma: no cover - dépendance optionnelle
    pd = None
    logger.exception("Could not import pandas; QCM will use the program fallback")


def _load_models() -> tuple[Any, Any]:
    model_path = AI_MODELS_DIR / "qcm_model.joblib"
    encoder_path = AI_MODELS_DIR / "qcm_label_encoder.joblib"
    if joblib is None or pd is None:
        logger.warning("QCM ML dependencies are unavailable; using program fallback")
        return None, None
    if not model_path.is_file() or not encoder_path.is_file():
        logger.warning("QCM model or label encoder is missing; using program fallback")
        return None, None
    try:
        return joblib.load(model_path), joblib.load(encoder_path)
    except Exception:
        logger.exception("Could not load QCM model files; using program fallback")
        return None, None


qcm_model, qcm_label_encoder = _load_models()

RECOMMENDATION_LABELS = {
    "IIT_Genie_Informatique": ("IIT — Génie Informatique", "IIT"),
    "IIT_Genie_Industriel_Civil": ("IIT — Génie Industriel & Civil", "IIT"),
    "ISB_Business_Finance": ("ISB — Business & Finance", "ISB"),
    "2i2S_Sciences_Sante": ("2i2S — Sciences de la Santé", "2i2S"),
    "ISA_Architecture_Design": ("ISA — Architecture & Design", "ISA"),
}


def _normalize(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value.lower())
    return "".join(char for char in normalized if not unicodedata.combining(char))


class QCMOrientationService:
    def __init__(self, programs: Optional[list] = None) -> None:
        self.models_dir = AI_MODELS_DIR
        self.programs = programs
        self.model = qcm_model
        self.label_encoder = qcm_label_encoder

    def predict_orientation(
        self,
        bac_section: str,
        bac_average: float,
        answers: dict,
        score_logique_code: Optional[int] = None,
        score_business_finance: Optional[int] = None,
        score_sante_biologie: Optional[int] = None,
        score_creativite_design: Optional[int] = None,
        score_ingenierie_meca_civil: Optional[int] = None,
        budget_annuel: Optional[int] = None,
    ) -> list[dict[str, Any]]:
        scores = {
            "score_logique_code": _answer_value(score_logique_code, answers, "score_logique_code", FALLBACK_SCORE),
            "score_business_finance": _answer_value(score_business_finance, answers, "score_business_finance", FALLBACK_SCORE),
            "score_sante_biologie": _answer_value(score_sante_biologie, answers, "score_sante_biologie", FALLBACK_SCORE),
            "score_creativite_design": _answer_value(score_creativite_design, answers, "score_creativite_design", FALLBACK_SCORE),
            "score_ingenierie_meca_civil": _answer_value(
                score_ingenierie_meca_civil, answers, "score_ingenierie_meca_civil", FALLBACK_SCORE
            ),
        }
        budget = _answer_value(budget_annuel, answers, "budget_annuel", 0, minimum=0)

        if self.model is not None and self.label_encoder is not None and pd is not None:
            row = {"bac_section": bac_section, "moyenne_bac": float(bac_average), **scores, "budget_annuel": budget}
            dataframe = pd.DataFrame([row], columns=MODEL_FEATURES)
            probabilities = self.model.predict_proba(dataframe)[0]
            ranked_positions = sorted(
                range(len(probabilities)), key=lambda index: float(probabilities[index]), reverse=True
            )[:3]
            class_values = getattr(self.model, "classes_", range(len(probabilities)))
            labels = self.label_encoder.inverse_transform([int(class_values[index]) for index in ranked_positions])
            return [
                _recommendation(str(code), float(probabilities[index]) * 100)
                for code, index in zip(labels, ranked_positions)
            ]

        return self._fallback_recommendations(bac_section, bac_average, answers)

    def _fallback_recommendations(self, bac_section: str, bac_average: float, answers: dict) -> list[dict[str, Any]]:
        programs = self.programs
        if programs is None:
            with SessionLocal() as db:
                programs = db.scalars(
                    select(Program).options(joinedload(Program.institution)).where(Program.is_active.is_(True))
                ).unique().all()

        interest_text = _normalize(" ".join([bac_section, *(str(answer) for answer in answers.values())]))
        interests = set(re.findall(r"[a-z0-9]+", interest_text))

        def profile_tokens(program: Program) -> set:
            profile = _normalize(
                " ".join(
                    filter(
                        None,
                        (
                            program.name_fr,
                            program.track,
                            program.description_fr or "",
                            program.career_outcomes_fr or "",
                        ),
                    )
                )
            )
            return set(re.findall(r"[a-z0-9]+", profile))

        def rank(program: Program) -> tuple:
            return (-len(interests & profile_tokens(program)), -bac_average, program.id)

        ranked_programs = sorted(programs, key=rank)[:3]
        program_matches = [(program, len(interests & profile_tokens(program))) for program in ranked_programs]
        best_score = max((match_count for _, match_count in program_matches), default=0)
        recommendations = []
        for program, match_count in program_matches:
            code, label, school = _fallback_program_label(program)
            score_percent = round(match_count / best_score * 100, 1) if best_score else 0.0
            recommendations.append({"code": code, "label": label, "school": school, "score_percent": score_percent})
        return recommendations


def _answer_value(explicit_value, answers: dict, key: str, default: int, minimum: int = 1) -> int:
    value = explicit_value if explicit_value is not None else answers.get(key, default)
    try:
        parsed_value = int(value)
    except (TypeError, ValueError):
        return default
    if parsed_value < minimum or (minimum == 1 and parsed_value > 10):
        return default
    return parsed_value


def _recommendation(code: str, score_percent: float) -> dict[str, Any]:
    label, school = RECOMMENDATION_LABELS.get(code, (code.replace("_", " "), ""))
    return {"code": code, "label": label, "school": school, "score_percent": round(score_percent, 1)}


def _fallback_program_label(program: Program) -> tuple[str, str, str]:
    school = program.institution.code if program.institution is not None else ""
    normalized_name = _normalize(program.name_fr)
    if "informatique" in normalized_name:
        code = "IIT_Genie_Informatique"
    elif "industri" in normalized_name or "civil" in normalized_name:
        code = "IIT_Genie_Industriel_Civil"
    elif school == "ISB":
        code = "ISB_Business_Finance"
    elif school == "2i2S":
        code = "2i2S_Sciences_Sante"
    elif school == "ISA":
        code = "ISA_Architecture_Design"
    else:
        slug = re.sub(r"[^a-z0-9]+", "_", normalized_name).strip("_")
        code = f"{school}_{slug}"
    label, school_label = RECOMMENDATION_LABELS.get(code, (f"{school} — {program.name_fr}", school))
    return code, label, school_label


def active_programs_with_institution(db) -> list:
    return list(
        db.scalars(select(Program).options(joinedload(Program.institution)).where(Program.is_active.is_(True)))
        .unique()
        .all()
    )
