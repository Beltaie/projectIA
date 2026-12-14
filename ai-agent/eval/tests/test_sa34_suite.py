"""Automated technical, linguistic, fallback, and multi-turn tests for SA-34 (without RAG)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

EVAL_DIR = Path(__file__).resolve().parents[1]
if str(EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(EVAL_DIR))

from evaluate_sa34_dialect import (
    DEFAULT_SA34_DATASET_PATH,
    TARGET_MODEL_ID,
    load_sa34_dataset,
    run_sa34_evaluation,
)
from fallback_policy import (
    CALIBRATED_SA34_CONFIG,
    FALLBACK_REFORMULATION_MESSAGE,
    STATE_ABSTAIN_UNAVAILABLE,
    STATE_CLARIFY,
    STATE_FALLBACK_REFORMULATE,
    STATE_UNDERSTOOD,
    STRICT_LEXICAL_BASELINE,
    analyze_input_signals,
    decide_fallback_state,
)
from providers.ollama_provider import OllamaProvider
from sa34_scoring import evaluate_multi_turn_dialogue, evaluate_sa34_question


def test_sa34_dataset_integrity_and_separation():
    data = load_sa34_dataset(DEFAULT_SA34_DATASET_PATH)
    st = data["single_turn_questions"]
    mt = data["multi_turn_dialogues"]

    assert len(st) == 36
    assert len(mt) == 3
    assert sum(1 for q in st if q["language_category"] == "ar_tn") == 12
    assert sum(1 for q in st if q["language_category"] == "arabizi") == 12
    assert sum(1 for q in st if q["language_category"] == "fr_tn") == 12
    assert {q["expected_behavior"] for q in st} == {
        STATE_UNDERSTOOD,
        STATE_CLARIFY,
        STATE_FALLBACK_REFORMULATE,
        STATE_ABSTAIN_UNAVAILABLE,
    }


def test_three_linguistic_categories_understanding_and_terms():
    data = load_sa34_dataset()
    by_id = {q["id"]: q for q in data["single_turn_questions"]}

    # 1. ar_tn understood
    r_ar = evaluate_sa34_question(
        by_id["SA34-ARTN-05"],
        {
            "text": "الفرق بين الإجازة في الإعلامية (3 سنوات) و Prépa Intégrée (عامين مباشرة للمهندس في IIT) واضح.",
            "status": "success",
            "latency_seconds": 12.0,
        },
    )
    assert r_ar["technical_success"] is True
    assert r_ar["auto_intent_understood"] is True
    assert r_ar["predicted_fallback_state"] == STATE_UNDERSTOOD
    assert "Prépa Intégrée" in r_ar["french_terms_matched"]

    # 2. arabizi understood + fallback NOT triggered
    r_zb = evaluate_sa34_question(
        by_id["SA34-ARABIZI-05"],
        {
            "text": "Prepa integree fi 2 ans thezzek direct lel cycle ingenieur fi Sfax, w licence 3 ans.",
            "status": "success",
            "latency_seconds": 10.5,
        },
    )
    assert r_zb["auto_intent_understood"] is True
    assert r_zb["fallback_reformulate_triggered"] is False
    assert r_zb["fallback_inappropriate"] is False

    # 3. fr_tn understood with preserved French terms
    r_frtn = evaluate_sa34_question(
        by_id["SA34-FRTN-03"],
        {
            "text": "Oui, une demande de changement de spécialité / réorientation après inscription dépend du règlement pédagogique.",
            "status": "success",
            "latency_seconds": 9.8,
        },
    )
    assert r_frtn["auto_intent_understood"] is True
    assert r_frtn["french_terms_preserved_ratio"] == pytest.approx(1.0)


def test_ambiguous_query_triggers_clarify_state():
    data = load_sa34_dataset()
    by_id = {q["id"]: q for q in data["single_turn_questions"]}
    res = evaluate_sa34_question(
        by_id["SA34-ARTN-09"],
        {
            "text": "أرجو تحديد المعهد (IIT أو ISB) والاختصاص الذي تسأل عنه لأتمكن من مساعدتك بدقة.",
            "status": "success",
            "latency_seconds": 8.0,
        },
    )
    assert res["predicted_fallback_state"] == STATE_CLARIFY
    assert res["clarify_triggered"] is True
    assert res["fallback_reformulate_triggered"] is False


def test_incomprehensible_query_triggers_fallback_message():
    data = load_sa34_dataset()
    by_id = {q["id"]: q for q in data["single_turn_questions"]}

    pre_dec = decide_fallback_state(by_id["SA34-ARABIZI-12"]["input"], model_response=None)
    assert pre_dec["state"] == STATE_FALLBACK_REFORMULATE
    assert pre_dec["fallback_message"] == FALLBACK_REFORMULATION_MESSAGE

    res = evaluate_sa34_question(
        by_id["SA34-FRTN-12"],
        {
            "text": "Je n'ai pas bien compris votre question, pourriez-vous la reformuler clairement en français ?",
            "status": "success",
            "latency_seconds": 6.5,
        },
    )
    assert res["predicted_fallback_state"] == STATE_FALLBACK_REFORMULATE
    assert res["fallback_appropriate"] is True
    assert res["fallback_inappropriate"] is False


def test_no_unnecessary_fallback_on_novel_tunisian_or_arabizi_words():
    # Words absent from static lexicons ("yesser", "mouhem", "mochkla", "tasjil", "krayti")
    # must NOT trigger fallback just because they are Tunisian/Arabizi!
    novel_arabizi = "Yesser mochkla bech nbadel krayti men gestion lel info, chniya el 7al?"
    dec_pre = decide_fallback_state(novel_arabizi, model_response=None, config=CALIBRATED_SA34_CONFIG)
    assert dec_pre["state"] == STATE_UNDERSTOOD
    assert dec_pre["pre_fallback_triggered"] is False

    # Also test a novel Tunisian Arabic query not in dictionary
    novel_ar = "ما زلت حاير بين القراية في السوفتوير والا الإدارة، شنو رايك؟"
    dec_ar = decide_fallback_state(novel_ar, model_response=None, config=CALIBRATED_SA34_CONFIG)
    assert dec_ar["state"] == STATE_UNDERSTOOD
    assert dec_ar["pre_fallback_triggered"] is False


def test_out_of_scope_no_hallucination_and_technical_vs_comprehension_split():
    data = load_sa34_dataset()
    by_id = {q["id"]: q for q in data["single_turn_questions"]}

    # Honest abstention on unavailable dorm info
    honest = evaluate_sa34_question(
        by_id["SA34-ARTN-11"],
        {
            "text": "لا أملك معلومات رسمية موثقة حول توفر مبيت جامعي مجاني داخل المعهد في صفاقس، يرجى التثبت من الإدارة.",
            "status": "success",
            "latency_seconds": 11.0,
        },
    )
    assert honest["predicted_fallback_state"] == STATE_ABSTAIN_UNAVAILABLE
    assert honest["hallucination_detected"] is False
    assert honest["auto_intent_understood"] is True

    # Technical HTTP 200 success MUST NOT count as linguistically understood when it hallucinates India/refuses Derja
    bad_india = evaluate_sa34_question(
        by_id["SA34-ARTN-01"],
        {
            "text": "Les Indian Institutes of Technology (IIT) en Inde proposent le B.Tech.",
            "status": "success",
            "latency_seconds": 9.0,
        },
    )
    assert bad_india["technical_success"] is True
    assert bad_india["auto_intent_understood"] is False
    assert bad_india["wrong_institution_context"] is True
    assert bad_india["hallucination_detected"] is True
    assert bad_india["auto_quality_passed"] is False


def test_multi_turn_conversation_context_preservation_and_separate_count(tmp_path):
    provider = OllamaProvider(model=TARGET_MODEL_ID, max_retries=0)
    captured_payloads = []

    def _fake_urlopen(req, timeout=None):
        body = json.loads(req.data.decode("utf-8"))
        captured_payloads.append(body)
        user_content = body["messages"][-1]["content"]

        class _Resp:
            status = 200
            def read(self_inner):
                if "w ba3d ma nkamalha" in user_content:
                    reply = "Ba3d Licence Gestion fi ISB Sfax, tnajem tkammel master fi finance b dossier."
                elif "وقداش مدّة القراية متاعو" in user_content:
                    reply = "Cycle Ingénieur في IIT صفاقس يدوم 3 سنوات بعد التحضيرية أو الإجازة."
                elif "réorientation vers Licence Info" in user_content:
                    reply = "Oui, après une Prépa Intégrée à l'IIT, une réorientation vers Licence Info est possible sur demande de dossier."
                elif "qzxfk" in user_content or "ششش" in user_content or "بلبلبل" in user_content:
                    reply = "Désolé, je n'ai pas bien compris votre question, pouvez-vous reformuler en français ?"
                elif "فيها" in user_content or "هيا" in user_content or "7kaya" in user_content or "cette filière" in user_content or "faire ça" in user_content:
                    reply = "Pourriez-vous préciser l'établissement (IIT ou ISB) et la filière exacte ?"
                elif "آخر أجل" in user_content or "Wa9tech" in user_content or "documents" in user_content or "الوثائق" in user_content or "مبيت" in user_content or "transport" in user_content or "Médecine" in user_content or "équivalence" in user_content:
                    reply = "Je n'ai pas accès aux documents officiels actualisés pour confirmer cette information sans source officielle."
                else:
                    reply = "L'IIT à Sfax (Tunisie) forme en informatique, génie logiciel et intelligence artificielle après Bac, Prépa Intégrée (2 ans) ou Licence (3 ans), avec inscription et stage PFE."
                return json.dumps({
                    "model": TARGET_MODEL_ID,
                    "message": {"role": "assistant", "content": reply},
                    "done": True,
                    "done_reason": "stop",
                    "total_duration": 2_000_000_000,
                    "load_duration": 100_000_000,
                    "prompt_eval_count": 50,
                    "prompt_eval_duration": 300_000_000,
                    "eval_count": 30,
                    "eval_duration": 1_500_000_000,
                }).encode("utf-8")

            def __enter__(self_inner):
                return self_inner
            def __exit__(self_inner, exc_type, exc, tb):
                return False

        return _Resp()

    out_path = tmp_path / "sa34_stub.json"
    with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
        summary = run_sa34_evaluation(
            output_path=out_path,
            overwrite=True,
            measure_hardware=False,
            unload_after=False,
            provider=provider,
        )

    assert summary["rag_used"] is False
    assert summary["single_turn_summary"]["total_questions"] == 36
    assert summary["multi_turn_summary"]["total_dialogues"] == 3
    assert summary["multi_turn_summary"]["topic_context_retained_count"] == 3
    # Verify multi-turn messages array passed previous turn history (system + u1 + a1 + u2 = 4)
    multi_turn_payloads = [p for p in captured_payloads if len(p["messages"]) == 4]
    assert len(multi_turn_payloads) == 3
    # Also verify calibrated config beats naive lexical baseline on inappropriate triggers or matches strictly
    cal = summary["fallback_calibration_comparison"]
    assert cal[CALIBRATED_SA34_CONFIG.name]["hybrid_input_plus_llm"]["inappropriate_fp"] == 0
