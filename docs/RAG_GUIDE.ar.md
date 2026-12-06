# دليل RAG — Compose AI (النسخة العربية)

> الفرع : `integration/compass-ai` · الخلفية : `backend/` (FastAPI + SQLAlchemy 2.0 + PostgreSQL/pgvector)
> النطاق : SA-39 الوثائق، SA-43 التحضير، SA-47 مزامنة PostgreSQL↔vector، SA-51 البحث الهجين، SA-52 الإجابة الموثوقة، SA-56 التقييم.

## 1. نظرة عامة

يجيب نظام RAG عن أسئلة المترشحين (بالفرنسية والدارجة التونسية/العربيزي والعربية والإنجليزية والصينية) **حصريًا من الوثائق الرسمية** التي يرفعها مسؤولو المؤسسات. لا مصدر = لا إجابة؛ ولا إعادة صياغة : الإجابة تجميع **حرفي** لمقاطع مسترجعة مع استشهادات (الوثيقة، المؤسسة، الصفحة).

| المكوّن | الملف | الدور |
|---|---|---|
| الرفع والإصدارات | `backend/api/routes/documents.py` | PDF/DOCX، إصدارات (نشط واحد فقط)، SyncJob |
| الاستخراج | `backend/services/document_extraction.py` | PyMuPDF / python-docx → صفحات |
| التقطيع | `backend/services/chunking.py` | صفحات → مقاطع متداخلة |
| التضمينات | `backend/services/embedding_service.py` | `mock` (حتمي، دون إنترنت) أو `bge-m3` (1024 بُعدًا، `EMBEDDING_PROVIDER=bge-m3`) |
| مزامنة PG↔vector | `backend/services/sync_service.py` + `POST /api/documents/sync-jobs/run` | مقاطع + تضمينات في `document_chunks`/`document_embeddings` (vector(1024)، فهرس HNSW بجيب التمام) |
| التطبيع v2 | `backend/services/text_normalization.py` | عربيزي (`9addech`→`قaddech`)، معجم دارجة → aliases فرنسية/إنجليزية، أشهر تونسية، كيانات (GLID, IIT…)، `expand_for_retrieval` (المصطلحات الأصلية **محفوظة** + aliases) |
| البحث الهجين | `backend/services/retrieval.py` | BM25 Okapi + كثيف بجيب التمام + دمج RRF (k=60) |
| الإجابة الموثوقة | `backend/services/answer_service.py` | مقاطع حرفية + استشهادات + **رفض** عند غياب مصدر داعم؛ قالب مترجم (fr/ar/en/zh) عبر `services/language_detect.py` |
| التقييم | `backend/eval/retrieval_benchmark.py`، `backend/eval/answer_benchmark.py` | Recall@5، MRR، زمن الاستجابة؛ دقة الرفض، تغطية الاستشهادات، Groundedness حرفية |

## 2. المعمارية الشاملة

```mermaid
flowchart LR
    Q[سؤال المترشح fr/derja/ar/en/zh] --> N[تطبيع v2 + توسيع]
    N --> B[BM25 Okapi]
    N --> D[كثيف جيب التمام pgvector 1024d HNSW]
    B --> R[RRF k=60]
    D --> R
    R --> G{مقطع داعم؟ bm25_rank}
    G -- لا --> REF[رفض بلغة السؤال]
    G -- نعم --> A[تجميع حرفي + استشهادات]
    A --> LANG[قالب مترجم fr/ar/en/zh]
    LANG --> OUT[AnswerResponse answer+language+confidence+citations]
    UP[رفع PDF/DOCX من المسؤول] --> EX[استخراج] --> CH[تقطيع] --> EM[تضمينات mock/BGE-M3] --> DB[(document_chunks + document_embeddings)]
    DB --> B
    DB --> D
```

## 3. كيف تترابط المكوّنات من أجل الموثوقية

1. **التطبيع → البحث** : `expand_for_retrieval("9addech les frais mta3 GLID?")` ينتج `قaddech les frais mtaع glid? combien frais tarif montant prix fee tuition scolarité` — الأصل محفوظ (BM25 دقيق + كيان GLID) والـ aliases تغطي معجم الوثائق. قياسًا : Recall@5 لمجموعة الأسئلة التونسية 0.750→1.000 (mock) وMRR 0.861→0.875 (BGE-M3 حقيقي).
2. **BM25 + كثيف → RRF** : BM25 للمفردات الدقيقة (رسوم، أكواد، أسماء) والكثيف للمعنى (الصياغات المرادفة)؛ RRF يدمج الرتب دون معايرة : `score = Σ 1/(60+rank)`؛ مقطع في القائمتين ≈ 0.0328.
3. **البحث → Groundedness** : لا يُعتد إلا بالمقاطع ذات `bm25_rank` (تداخل معجمي حقيقي مع السؤال الموسّع) وإلا **رفض**. المقتطفات (≤300 محرفًا، قطع عند الجملة) منسوخة حرفيًا؛ يختبر `test_answer_is_verbatim_grounded` ومقياس `verbatim_groundedness` ذلك في كل تشغيل.
4. **كشف اللغة → القالب** : كشف بالكتابة (صينية/عربية) وأرقام العربيزي (`9addech`، `mta3`) وعلامات إنجليزية؛ المقدمة و«المصادر» والرفض تُصدر بلغة السؤال. المقاطع تبقى حرفية؛ الصياغة الطليقة بلغة السؤال تأتي مع الـ LLM (القسم 5).
5. **الإصدارات والمزامنة** : إصدار نشط واحد لكل وثيقة؛ البحث يقرأ مقاطع الإصدار النشط فقط فلا تسريب لبيانات قديمة.

## 4. عقود API

- `POST /api/rag/search` → `{query, normalized_query, expanded_query, entities, results[...]}`
- `POST /api/rag/answer` → `{query, expanded_query, answer, refused, confidence, language, citations[...]}`
- `POST /api/documents/upload` (RESPONSABLE/ADMINISTRATEUR) ثم `POST /api/documents/sync-jobs/run`.

## 5. دمج LLM (السبرينت 1، المسؤول : ML)

المولّد الاستخراجي **نائب تعاقدي** : استبدله بـ LLM دون لمس المسارات أو الواجهة.

1. **توليد موثّق** : بعد `retrieve(...)` مرّر مقتطفات المقاطع الداعمة إلى الـ LLM مع تعليمة «أجب بلغة السؤال واستشهد بـ [i]»؛ احتفظ بـ `citations` و`refused` (رفض عند غياب مقطع داعم أو خروج عن السياق).
2. **استدعاء الأدوات** : أدوات جاهزة بعقود مستقرة : `rag_search`، `rag_answer`، `list_programs`، `program_fees`، `admission_conditions`، `deadlines`، `qcm_submit`؛ الحلقة : النموذج يختار أداة، الخلفية تنفّذ، النموذج يولّف مع الاستشهادات.
3. **بنشمارك استخدام الـ LLM** (تمديد `eval/answer_benchmark.py`) : groundedness، citation_recall، دقة الرفض، وفاء اللغة، زمن p50/p95، تكلفة/توكن لكل سؤال؛ قارن : استخراجي (الأساس الحالي 1.0/1.0/1.0)، LLM دون RAG، LLM+RAG، LLM+RAG+أدوات؛ أنتج `eval/llm_benchmark_report.json` من تشغيل حقيقي فقط.

## 6. المتبقي

- **ML** : اختيار الـ LLM وتبريره، التوليد الموثّق، بنشمارك الـ LLM.
- **YE** : orchestration الوكيل (SA-59/60/64) على `/api/rag/*` و`/api/chat`.
- **WG** : `/api/applications` و`/api/interviews` (الواجهة تستدعيها بالفعل).
- **الإدارة** : endpoints لتعديل/حذف البرامج.

## 7. البدء على حاسوب جديد

```bash
git clone <repo> && git checkout integration/compass-ai
docker compose up -d --build     # db 5434 + Flyway + backend 8000 + frontend 3000
cd backend && pip install -r requirements.txt && python -m pytest -q   # 91 passed
python -m eval.retrieval_benchmark && python -m eval.answer_benchmark
cd ../frontend && npm install && npm run dev
```

فخاخ ويندوز : المنفذ 5432 محجوز بـ PostgreSQL أصيل (الـ compose ينشر 5434)؛ `NO_PROXY` الذي يحتوي `[::1]` يكسر httpx؛ حمّل `sentence_transformers` قبل استيرادات database مع `EMBEDDING_PROVIDER=bge-m3`؛ scikit-learn **==1.6.1** إلزامي لـ `ai_models/qcm_model.joblib`. حسابات تجريبية : `admin@smartcampus.tn` / `responsable.iit@smartcampus.tn` بكلمة سر `secret123`.
