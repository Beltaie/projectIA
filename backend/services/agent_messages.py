"""Messages localisés de l'agent (fr / en / ar). Le chinois retombe sur l'anglais.

Seuls les gabarits sont traduits : les données du catalogue (noms de formations,
conditions, sources) restent verbatim, comme pour le RAG (SA-52).
"""

from __future__ import annotations

from typing import Dict

MESSAGES: Dict[str, Dict[str, str]] = {
    "fr": {
        "programs_header": "Formations publiées dans le catalogue :",
        "greeting_welcome": (
            "Marhba ! Je suis l'assistant SmartCampus AI (IIT & ISB Sfax). "
            "Je peux vous aider sur les formations, tarifs, conditions d'admission, dates limites, "
            "votre orientation, votre préinscription, la réservation d'un créneau ou votre entretien interactif."
        ),
        "no_programs": "Aucune formation active trouvée correspondant à votre demande.",
        "language_label": "langue",
        "fees_header": "Tarifs officiels publiés :",
        "no_fees": "Aucun tarif publié trouvé pour cette formation dans le catalogue.",
        "promotions_label": "Promotions",
        "conditions_header": "Conditions d'admission publiées :",
        "no_conditions": "Aucune condition d'admission publiée trouvée pour cette formation.",
        "required_diploma_label": "Diplôme requis",
        "deadlines_header": "Calendrier et dates limites publiés :",
        "no_deadlines": "Aucune date limite publiée trouvée pour cette formation.",
        "orientation_header": "Recommandations d'orientation personnalisées :",
        "no_recommendations": "Aucune formation active ne correspond actuellement à ces critères.",
        "fee_per_year": "{amount} TND/an",
        "fee_not_published": "tarif non publié",
        "profile_compatible": "profil compatible",
        "warning_label": "Attention",
        "not_eligible_label": "Non éligible en l'état",
        "prereg_need_program": "Pour préparer votre préinscription, veuillez préciser la formation souhaitée ({codes}).",
        "prereg_summary": "Préinscription à la formation {name} ({code}) pour l'année {year}.",
        "prereg_recap": (
            "Récapitulatif de votre préinscription :\n"
            "- Candidat : {candidate_name}\n"
            "- Formation : {program_name} ({program_code}) — Année : {academic_year}\n"
            "- Téléphone : {phone}\n"
            "- Bac / Diplôme : {bac_info}\n"
            "- Niveau actuel : {level}\n"
            "- Statut à l'enregistrement : {target_mode}"
        ),
        "prereg_missing_hint": (
            "Informations complémentaires utiles avant confirmation : {fields}. "
            "Vous pouvez les envoyer maintenant pour enrichir votre récapitulatif, ou confirmer directement avec le jeton ci-dessous."
        ),
        "prereg_prepared": (
            "{summary}\n"
            "Rien n'est encore enregistré. Confirmez explicitement avec le jeton fourni pour enregistrer votre préinscription."
        ),
        "slots_header": "Créneaux d'entretien disponibles :",
        "no_slots": "Aucun créneau d'entretien disponible trouvé pour le moment.",
        "book_need_application": (
            "Pour réserver un rendez-vous, vous devez d'abord disposer d'une préinscription soumise "
            "(souhaitez-vous d'abord vous préinscrire ?)."
        ),
        "book_choose_application": "Plusieurs préinscriptions sont éligibles. Laquelle concerne ce rendez-vous : {apps} ?",
        "book_choose_slot": "Veuillez choisir le numéro de créneau souhaité (ex: « créneau #12 ») parmi les disponibilités ci-dessus.",
        "book_slot_unavailable": "Le créneau #{slot_id} est déjà réservé ou indisponible. Merci d'en choisir un autre.",
        "book_summary": (
            "Récapitulatif de réservation de rendez-vous :\n"
            "- Préinscription : {application_number} ({program_name})\n"
            "- Créneau #{slot_id} : {scheduled_at} ({duration} min, {modality}){location}"
        ),
        "book_prepared": (
            "{summary}\n"
            "Le créneau n'est pas encore réservé. Confirmez explicitement avec le jeton fourni pour bloquer ce rendez-vous."
        ),
        "int_need_application": (
            "Pour passer un entretien interactif, vous devez d'abord soumettre une préinscription."
        ),
        "int_choose_application": "Plusieurs candidatures sont éligibles. Pour laquelle souhaitez-vous passer l'entretien interactif : {apps} ?",
        "int_question_prompt": (
            "Entretien interactif {session_number} ({program_code}) — Question {order}/{total} [{difficulty_label} · {type_label}] :\n"
            "{question_text}"
        ),
        "int_resumed_prompt": (
            "Reprise de votre entretien {session_number} ({answered}/{total} réponses enregistrées) — Question {order}/{total} :\n"
            "{question_text}"
        ),
        "int_answer_next_question": (
            "Réponse enregistrée ({answered}/{total}).\n\n"
            "Question {order}/{total} [{difficulty_label} · {type_label}] :\n"
            "{question_text}"
        ),
        "int_completed": (
            "Merci ! Votre entretien interactif {session_number} ({program_code}) est terminé : "
            "les {answered}/{total} réponses ont bien été enregistrées."
        ),
        "int_cancelled": "Votre entretien interactif {session_number} a bien été annulé.",
        "int_paused": (
            "Votre entretien interactif {session_number} est mis en pause. "
            "Votre progression ({answered}/{total}) est conservée : dites « reprendre mon entretien » pour continuer."
        ),
        "clarify_intro": "Pour vous orienter précisément, pouvez-vous me préciser : {fields} ?",
        "clarify_optional": "Vous pouvez aussi indiquer votre budget annuel (TND) et la langue de formation souhaitée (FR ou EN).",
        "field_diplome": "votre diplôme actuel (ex. Baccalauréat, Licence, Prépa)",
        "field_niveau": "votre niveau ou moyenne (ex. 14.5/20)",
        "field_domaine": "votre domaine d'intérêt (ex. informatique, finance, ingénierie)",
        "field_objectifs": "vos objectifs (ex. cycle ingénieur, licence, emploi)",
        "guard_tool_disabled": "Ce service est actuellement désactivé par l'administration.",
        "guard_auth_required": "Cette action nécessite d'être connecté avec un compte candidat.",
        "guard_role_forbidden": "Votre profil n'est pas autorisé à utiliser ce service.",
        "guard_rate_limited": "Trop de demandes pour ce service. Merci de réessayer dans quelques minutes.",
        "guard_repetitive": "Cette même demande a été répétée plusieurs fois. Merci de patienter ou de reformuler.",
        # Orientation reasons / warnings
        "r_language_ok": "Langue d'enseignement conforme ({lang})",
        "w_language": "Langue du programme ({lang}) différente de votre préférence ({pref})",
        "r_domain": "Adéquation avec votre domaine ({domain})",
        "r_goal_engineer": "Correspond à votre objectif de cycle ingénieur",
        "r_goal_licence": "Correspond à votre objectif de licence",
        "r_goal_prepa": "Prépare l'accès au cycle ingénieur (votre objectif)",
        "r_diploma_ok": "Diplôme compatible avec le prérequis ({required})",
        "w_diploma": "Prérequis diplôme non satisfait : {required}",
        "w_diploma_unknown": "Prérequis diplôme à vérifier : {required}",
        "r_condition": "Condition : {condition}",
        "r_average_ok": "Votre moyenne ({avg}/20) atteint le minimum indiqué ({min}/20)",
        "w_average": "Votre moyenne ({avg}/20) est inférieure au minimum indiqué ({min}/20)",
        "r_budget_ok": "Frais ({fee} TND) dans votre budget ({budget} TND)",
        "w_budget": "Frais ({fee} TND) supérieurs à votre budget ({budget} TND)",
    },
    "en": {
        "programs_header": "Programs published in the catalog:",
        "greeting_welcome": (
            "Hello! I am the SmartCampus AI assistant (IIT & ISB Sfax). "
            "I can help you with programs, tuition fees, admission requirements, deadlines, "
            "personalized guidance, pre-registration, interview slot booking, or your interactive interview."
        ),
        "no_programs": "No active program matches your request.",
        "language_label": "language",
        "fees_header": "Official published fees:",
        "no_fees": "No published fee was found for this program in the catalog.",
        "promotions_label": "Promotions",
        "conditions_header": "Published admission requirements:",
        "no_conditions": "No published admission requirement was found for this program.",
        "required_diploma_label": "Required diploma",
        "deadlines_header": "Published calendar and deadlines:",
        "no_deadlines": "No published deadline was found for this program.",
        "orientation_header": "Personalized program recommendations:",
        "no_recommendations": "No active program currently matches these criteria.",
        "fee_per_year": "{amount} TND/year",
        "fee_not_published": "fee not published",
        "profile_compatible": "compatible profile",
        "warning_label": "Warning",
        "not_eligible_label": "Not eligible as things stand",
        "prereg_need_program": "To prepare your pre-registration, please tell me which program you want ({codes}).",
        "prereg_summary": "Pre-registration for {name} ({code}) for the {year} academic year.",
        "prereg_recap": (
            "Pre-registration summary:\n"
            "- Candidate: {candidate_name}\n"
            "- Program: {program_name} ({program_code}) — Year: {academic_year}\n"
            "- Phone: {phone}\n"
            "- Diploma / Bac: {bac_info}\n"
            "- Current level: {level}\n"
            "- Registration mode: {target_mode}"
        ),
        "prereg_missing_hint": (
            "Helpful missing details before confirming: {fields}. "
            "You can send them now to complete your summary, or confirm directly with the token below."
        ),
        "prereg_prepared": (
            "{summary}\n"
            "Nothing has been saved yet. Confirm explicitly with the provided token to save your pre-registration."
        ),
        "slots_header": "Available interview slots:",
        "no_slots": "No available interview slot found at the moment.",
        "book_need_application": (
            "To book an interview slot, you first need a submitted pre-registration "
            "(would you like to start one first?)."
        ),
        "book_choose_application": "Multiple eligible applications found. Which one is this appointment for: {apps}?",
        "book_choose_slot": "Please choose a slot ID (e.g. 'slot #12') from the available slots above.",
        "book_slot_unavailable": "Slot #{slot_id} is already reserved or unavailable. Please pick another available slot.",
        "book_summary": (
            "Interview appointment summary:\n"
            "- Application: {application_number} ({program_name})\n"
            "- Slot #{slot_id}: {scheduled_at} ({duration} min, {modality}){location}"
        ),
        "book_prepared": (
            "{summary}\n"
            "The slot is not booked yet. Confirm explicitly with the provided token to reserve this appointment."
        ),
        "int_need_application": (
            "To start an interactive interview, you first need a submitted pre-registration."
        ),
        "int_choose_application": "Multiple eligible applications found. Which one is this interactive interview for: {apps}?",
        "int_question_prompt": (
            "Interactive interview {session_number} ({program_code}) — Question {order}/{total} [{difficulty_label} · {type_label}]:\n"
            "{question_text}"
        ),
        "int_resumed_prompt": (
            "Resuming your interview {session_number} ({answered}/{total} answers saved) — Question {order}/{total}:\n"
            "{question_text}"
        ),
        "int_answer_next_question": (
            "Answer saved ({answered}/{total}).\n\n"
            "Question {order}/{total} [{difficulty_label} · {type_label}]:\n"
            "{question_text}"
        ),
        "int_completed": (
            "Thank you! Your interactive interview {session_number} ({program_code}) is completed: "
            "all {answered}/{total} answers have been recorded."
        ),
        "int_cancelled": "Your interactive interview {session_number} has been cancelled.",
        "int_paused": (
            "Your interactive interview {session_number} is paused. "
            "Your progress ({answered}/{total}) is saved: say 'resume my interview' to continue."
        ),
        "clarify_intro": "To guide you accurately, could you tell me: {fields}?",
        "clarify_optional": "You can also give your annual budget (TND) and preferred teaching language (FR or EN).",
        "field_diplome": "your current diploma (e.g. Baccalaureate, Bachelor, preparatory cycle)",
        "field_niveau": "your level or average grade (e.g. 14.5/20)",
        "field_domaine": "your field of interest (e.g. computer science, finance, engineering)",
        "field_objectifs": "your goals (e.g. engineering degree, bachelor, job)",
        "guard_tool_disabled": "This service is currently disabled by the administration.",
        "guard_auth_required": "This action requires signing in with a candidate account.",
        "guard_role_forbidden": "Your account is not allowed to use this service.",
        "guard_rate_limited": "Too many requests for this service. Please try again in a few minutes.",
        "guard_repetitive": "This same request was repeated several times. Please wait or rephrase.",
        "r_language_ok": "Teaching language matches ({lang})",
        "w_language": "Program language ({lang}) differs from your preference ({pref})",
        "r_domain": "Matches your field ({domain})",
        "r_goal_engineer": "Matches your engineering-degree goal",
        "r_goal_licence": "Matches your bachelor goal",
        "r_goal_prepa": "Leads to the engineering cycle (your goal)",
        "r_diploma_ok": "Diploma meets the requirement ({required})",
        "w_diploma": "Diploma requirement not met: {required}",
        "w_diploma_unknown": "Diploma requirement to check: {required}",
        "r_condition": "Requirement: {condition}",
        "r_average_ok": "Your average ({avg}/20) meets the stated minimum ({min}/20)",
        "w_average": "Your average ({avg}/20) is below the stated minimum ({min}/20)",
        "r_budget_ok": "Fees ({fee} TND) within your budget ({budget} TND)",
        "w_budget": "Fees ({fee} TND) above your budget ({budget} TND)",
    },
    "ar": {
        "programs_header": "التكوينات المنشورة في الدليل:",
        "greeting_welcome": (
            "مرحبًا! أنا مساعد SmartCampus AI (IIT و ISB صفاقس). "
            "يمكنني مساعدتك بخصوص التكوينات، المعاليم، شروط القبول، الآجال، التوجيه، التسجيل المسبق، حجز موعد أو المقابلة التفاعلية."
        ),
        "no_programs": "لا يوجد تكوين نشط يطابق طلبك.",
        "language_label": "لغة التدريس",
        "fees_header": "المعاليم الرسمية المنشورة:",
        "no_fees": "لم يتم العثور على معاليم منشورة لهذا التكوين.",
        "promotions_label": "التخفيضات",
        "conditions_header": "شروط القبول المنشورة:",
        "no_conditions": "لم يتم العثور على شروط قبول منشورة لهذا التكوين.",
        "required_diploma_label": "الشهادة المطلوبة",
        "deadlines_header": "الرزنامة والآجال المنشورة:",
        "no_deadlines": "لم يتم العثور على آجال منشورة لهذا التكوين.",
        "orientation_header": "توصيات توجيه مخصصة:",
        "no_recommendations": "لا يوجد حاليًا تكوين نشط يطابق هذه المعايير.",
        "fee_per_year": "{amount} د.ت/سنة",
        "fee_not_published": "المعلوم غير منشور",
        "profile_compatible": "ملف متوافق",
        "warning_label": "تنبيه",
        "not_eligible_label": "غير مؤهل حاليًا",
        "prereg_need_program": "لإعداد التسجيل المسبق، يرجى تحديد التكوين المطلوب ({codes}).",
        "prereg_summary": "تسجيل مسبق في {name} ({code}) للسنة الجامعية {year}.",
        "prereg_recap": (
            "ملخص التسجيل المسبق:\n"
            "- المترشح: {candidate_name}\n"
            "- التكوين: {program_name} ({program_code}) — السنة: {academic_year}\n"
            "- الهاتف: {phone}\n"
            "- الشهادة / الباكالوريا: {bac_info}\n"
            "- المستوى الحالي: {level}\n"
            "- صيغة التسجيل: {target_mode}"
        ),
        "prereg_missing_hint": (
            "بيانات إضافية مفيدة قبل التأكيد: {fields}. "
            "يمكنك إرسالها الآن لاستكمال الملخص، أو التأكيد مباشرة بالرمز أسفله."
        ),
        "prereg_prepared": (
            "{summary}\n"
            "لم يتم حفظ أي شيء بعد. يرجى التأكيد صراحةً باستعمال الرمز المقدم لإتمام التسجيل المسبق."
        ),
        "slots_header": "المواعيد المتاحة للمقابلة:",
        "no_slots": "لا توجد مواعيد متاحة للمقابلة حاليًا.",
        "book_need_application": "لحجز موعد مقابلة، يجب أولاً تقديم مطلب تسجيل مسبق.",
        "book_choose_application": "لديك عدة مطالب مؤهلة. أي مطلب يهمه هذا الموعد: {apps}؟",
        "book_choose_slot": "يرجى اختيار رقم الموعد المطلوب (مثال: #12) من القائمة أعلاه.",
        "book_slot_unavailable": "الموعد #{slot_id} محجوز بالفعل أو غير متاح. يرجى اختيار موعد آخر.",
        "book_summary": (
            "ملخص حجز موعد المقابلة:\n"
            "- المطلب: {application_number} ({program_name})\n"
            "- الموعد #{slot_id}: {scheduled_at} ({duration} دقيقة، {modality}){location}"
        ),
        "book_prepared": (
            "{summary}\n"
            "لم يتم حجز الموعد بعد. يرجى التأكيد صراحةً بالرمز المقدم لتثبيت الموعد."
        ),
        "int_need_application": "لإجراء المقابلة التفاعلية، يجب أولاً تقديم مطلب تسجيل مسبق.",
        "int_choose_application": "لديك عدة مطالب مؤهلة. لأي مطلب تريد إجراء المقابلة التفاعلية: {apps}؟",
        "int_question_prompt": (
            "المقابلة التفاعلية {session_number} ({program_code}) — السؤال {order}/{total} [{difficulty_label} · {type_label}]:\n"
            "{question_text}"
        ),
        "int_resumed_prompt": (
            "استئناف المقابلة {session_number} ({answered}/{total} إجابات مسجلة) — السؤال {order}/{total}:\n"
            "{question_text}"
        ),
        "int_answer_next_question": (
            "تم تسجيل إجابتك ({answered}/{total}).\n\n"
            "السؤال {order}/{total} [{difficulty_label} · {type_label}]:\n"
            "{question_text}"
        ),
        "int_completed": (
            "شكرًا لك! انتهت المقابلة التفاعلية {session_number} ({program_code}): "
            "تم تسجيل جميع الإجابات ({answered}/{total}) بنجاح."
        ),
        "int_cancelled": "تم إلغاء المقابلة التفاعلية {session_number}.",
        "int_paused": (
            "تم إيقاف المقابلة التفاعلية {session_number} مؤقتًا مع حفظ التقدم ({answered}/{total})."
        ),
        "clarify_intro": "لتوجيهك بدقة، هل يمكنك أن تحدد: {fields}؟",
        "clarify_optional": "يمكنك أيضًا ذكر ميزانيتك السنوية (د.ت) ولغة التدريس المفضلة (FR أو EN).",
        "field_diplome": "شهادتك الحالية (مثال: باكالوريا، إجازة، مرحلة تحضيرية)",
        "field_niveau": "مستواك أو معدلك (مثال: 14.5/20)",
        "field_domaine": "مجال اهتمامك (مثال: إعلامية، مالية، هندسة)",
        "field_objectifs": "أهدافك (مثال: مرحلة مهندس، إجازة، عمل)",
        "guard_tool_disabled": "هذه الخدمة معطلة حاليًا من قبل الإدارة.",
        "guard_auth_required": "تتطلب هذه العملية تسجيل الدخول بحساب مترشح.",
        "guard_role_forbidden": "حسابك غير مخول لاستعمال هذه الخدمة.",
        "guard_rate_limited": "طلبات كثيرة لهذه الخدمة. يرجى المحاولة بعد بضع دقائق.",
        "guard_repetitive": "تم تكرار نفس الطلب عدة مرات. يرجى الانتظار أو إعادة الصياغة.",
        "r_language_ok": "لغة التدريس مطابقة ({lang})",
        "w_language": "لغة البرنامج ({lang}) مختلفة عن تفضيلك ({pref})",
        "r_domain": "يتوافق مع مجالك ({domain})",
        "r_goal_engineer": "يتوافق مع هدفك في مرحلة المهندسين",
        "r_goal_licence": "يتوافق مع هدفك في الإجازة",
        "r_goal_prepa": "يمهد للالتحاق بمرحلة المهندسين (هدفك)",
        "r_diploma_ok": "الشهادة تستوفي الشرط ({required})",
        "w_diploma": "شرط الشهادة غير مستوفى: {required}",
        "w_diploma_unknown": "شرط الشهادة يجب التحقق منه: {required}",
        "r_condition": "الشرط: {condition}",
        "r_average_ok": "معدلك ({avg}/20) يبلغ الحد الأدنى المذكور ({min}/20)",
        "w_average": "معدلك ({avg}/20) أقل من الحد الأدنى المذكور ({min}/20)",
        "r_budget_ok": "المعاليم ({fee} د.ت) ضمن ميزانيتك ({budget} د.ت)",
        "w_budget": "المعاليم ({fee} د.ت) تتجاوز ميزانيتك ({budget} د.ت)",
    },
}


def msg(language: str, key: str, **kwargs: object) -> str:
    """Return the localized message (fallback: en for zh, then fr)."""
    lang = language if language in MESSAGES else ("en" if language == "zh" else "fr")
    template = MESSAGES[lang].get(key) or MESSAGES["fr"][key]
    return template.format(**kwargs) if kwargs else template
