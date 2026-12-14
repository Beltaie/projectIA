from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class QCMSubmit(BaseModel):
    bac_section: str
    bac_average: float
    score_logique_code: Optional[int] = None
    score_business_finance: Optional[int] = None
    score_sante_biologie: Optional[int] = None
    score_creativite_design: Optional[int] = None
    score_ingenierie_meca_civil: Optional[int] = None
    budget_annuel: Optional[int] = None
    answers: Dict[str, str] = Field(default_factory=dict)
    session_id: Optional[str] = None


class QCMRecommendation(BaseModel):
    code: str
    label: str
    school: str
    score_percent: float


class QCMResult(BaseModel):
    submission_id: int
    recommended_programs: List[QCMRecommendation]
