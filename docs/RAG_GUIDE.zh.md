# RAG 指南 — Compose AI（中文版）

> 分支：`integration/compass-ai` · 后端：`backend/`（FastAPI + SQLAlchemy 2.0 + PostgreSQL/pgvector）
> 范围：SA-39 文档、SA-43 预处理、SA-47 PostgreSQL↔vector 同步、SA-51 混合检索、SA-52 有据回答、SA-56 评估。

## 1. 概述

RAG 仅依据各学院负责人上传的**官方文档**回答考生问题（法语、突尼斯方言/Arabizi、阿拉伯语、英语、中文）。没有来源就不回答；不改写原文：回答由检索到的段落**逐字**组装，并附引用（文档、学院、页码）。

| 组件 | 文件 | 作用 |
|---|---|---|
| 上传与版本 | `backend/api/routes/documents.py` | PDF/DOCX、版本（唯一激活版本，部分唯一索引）、SyncJob |
| 文本抽取 | `backend/services/document_extraction.py` | PyMuPDF / python-docx → 页面 |
| 分块 | `backend/services/chunking.py` | 页面 → 重叠 chunk |
| 向量嵌入 | `backend/services/embedding_service.py` | `mock`（确定性、离线）或 `bge-m3`（1024 维，`EMBEDDING_PROVIDER=bge-m3`） |
| PG↔vector 同步 | `backend/services/sync_service.py` + `POST /api/documents/sync-jobs/run` | chunk 与向量写入 `document_chunks`/`document_embeddings`（vector(1024)、HNSW 余弦） |
| 归一化 v2 | `backend/services/text_normalization.py` | Arabizi（`9addech`→`قaddech`）、方言词典→法/英别名、突尼斯月份、实体（GLID、IIT…）、`expand_for_retrieval`（**保留**原词 + 别名） |
| 混合检索 | `backend/services/retrieval.py` | Okapi BM25 + 稠密余弦 + RRF 融合（k=60） |
| 有据回答 | `backend/services/answer_service.py` | 逐字摘录 + 引用 + 无支持段落时**拒答**；按检测语言本地化模板（fr/ar/en/zh，见 `services/language_detect.py`） |
| 评估 | `backend/eval/retrieval_benchmark.py`、`backend/eval/answer_benchmark.py` | Recall@5、MRR、延迟；refusal_accuracy、citation_coverage、verbatim_groundedness |

## 2. 总体架构

```mermaid
flowchart LR
    Q[考生提问 fr/derja/ar/en/zh] --> N[归一化 v2 + 查询扩展]
    N --> B[Okapi BM25]
    N --> D[稠密余弦 pgvector 1024d HNSW]
    B --> R[RRF k=60]
    D --> R
    R --> G{有支持段落? bm25_rank}
    G -- 否 --> REF[按检测语言拒答]
    G -- 是 --> A[逐字组装 + 引用]
    A --> LANG[本地化模板 fr/ar/en/zh]
    LANG --> OUT[AnswerResponse answer+language+confidence+citations]
    UP[负责人上传 PDF/DOCX] --> EX[抽取] --> CH[分块] --> EM[嵌入 mock/BGE-M3] --> DB[(document_chunks + document_embeddings)]
    DB --> B
    DB --> D
```

## 3. 组件如何联动以保证可靠性

1. **归一化 → 检索**：`expand_for_retrieval("9addech les frais mta3 GLID?")` 生成 `قaddech les frais mtaع glid? combien frais tarif montant prix fee tuition scolarité`——原词保留（精确 BM25 + 实体 GLID），别名覆盖文档词汇。实测：突尼斯语子集 Recall@5 0.750→1.000（mock），MRR 0.861→0.875（真实 BGE-M3）。
2. **BM25 + 稠密 → RRF**：BM25 负责精确词汇（费用、代码、名称），稠密负责语义（ paraphrase）；RRF 无需分数校准即融合排名：`score = Σ 1/(60+rank)`；同时出现在两个榜单的 chunk ≈ 0.0328。
3. **检索 → 有据性**：只允许具有 `bm25_rank`（与扩展查询存在真实词汇重叠）的 chunk 支撑回答，否则**拒答**。摘录（≤300 字符、按句截断）逐字复制；`test_answer_is_verbatim_grounded` 与基准的 `verbatim_groundedness` 每次运行都会复核。
4. **语言检测 → 模板**：按文字（中文/阿文）、Arabizi 数字（`9addech`、`mta3`）、英语标志词检测语言；引言/“来源”/拒答话术以提问语言输出。摘录保持逐字；流畅的同语言生成将由 LLM 提供（第 5 节）。
5. **版本与同步**：每个文档仅一个激活版本；检索只读激活版本的 chunk，旧数据不会泄漏。

## 4. API 契约

- `POST /api/rag/search` → `{query, normalized_query, expanded_query, entities, results[...]}`
- `POST /api/rag/answer` → `{query, expanded_query, answer, refused, confidence, language, citations[...]}`
- `POST /api/documents/upload`（RESPONSABLE/ADMINISTRATEUR）后 `POST /api/documents/sync-jobs/run`。

## 5. 接入 LLM（Sprint 1，负责人：ML）

抽取式生成器是**契约占位**：替换为 LLM 时无需改动路由或前端。

1. **有据生成**：在 `retrieve(...)` 之后，把支持段落的摘录交给 LLM，指令为“用提问语言回答并引用 [i]”；保留 `citations` 与 `refused`（无支持段落或模型脱离上下文时拒答）。
2. **工具调用**：开放稳定工具：`rag_search`、`rag_answer`、`list_programs`、`program_fees`、`admission_conditions`、`deadlines`、`qcm_submit`；循环：模型选工具 → 后端执行 → 模型带引用综合。
3. **LLM 使用基准**（扩展 `eval/answer_benchmark.py`）：groundedness、citation_recall、拒答准确率、语言保真、p50/p95 延迟、每问 token/成本；对比：抽取式基线（当前 1.0/1.0/1.0）、无 RAG 的 LLM、LLM+RAG、LLM+RAG+工具；仅以真实运行产出 `eval/llm_benchmark_report.json`。

## 6. 待办

- **ML**：LLM 选型与论证、有据生成、LLM 基准。
- **YE**：Agent 编排（SA-59/60/64），基于 `/api/rag/*` 与 `/api/chat`。
- **WG**：`/api/applications`、`/api/interviews`（前端已在调用）。
- **管理端**：专业的 PUT/DELETE 接口。

## 7. 新电脑上手

```bash
git clone <repo> && git checkout integration/compass-ai
docker compose up -d --build     # db 5434 + Flyway + backend 8000 + frontend 3000
cd backend && pip install -r requirements.txt && python -m pytest -q   # 91 passed
python -m eval.retrieval_benchmark && python -m eval.answer_benchmark
cd ../frontend && npm install && npm run dev
```

Windows 陷阱：主机 5432 被原生 PostgreSQL 占用（compose 发布 5434）；`NO_PROXY` 含 `[::1]` 会破坏 httpx；使用 `EMBEDDING_PROVIDER=bge-m3` 时需在 database 导入前预加载 `sentence_transformers`；`ai_models/qcm_model.joblib` 要求 scikit-learn **==1.6.1**。演示账号：`admin@smartcampus.tn` / `responsable.iit@smartcampus.tn`，密码 `secret123`。
