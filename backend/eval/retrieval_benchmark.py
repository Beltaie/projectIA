"""Benchmark de récupération documentaire (support SA-56).

Compare quatre configurations sur un corpus étiqueté multilingue :
dense-only, BM25-only, hybride RRF, hybride RRF sans normalisation.
Mesures : Recall@5, MRR, latence moyenne. Aucun résultat n'est inventé :
le rapport JSON est produit par l'exécution réelle de ce script.

Usage (depuis backend/) : python -m eval.retrieval_benchmark
"""

import json
import time
from pathlib import Path
from statistics import mean
from typing import Dict, List, Set, Tuple

from config.settings import settings

# Windows : un echec de connexion psycopg (PostgreSQL local injoignable) suivi
# de l'import de sentence_transformers provoque un segfault natif (conflit de
# DLL). Precharger sentence_transformers avant database/psycopg l'evite.
if settings.embedding_provider.strip().lower() != "mock":
    import sentence_transformers  # noqa: F401

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models.catalog import Institution
from models.document import Document, DocumentChunk, DocumentVersion
from services.chunking import chunk_pages
from services.document_extraction import ExtractedPage
from services.embedding_service import get_embedding_provider
from services.retrieval import retrieve

HERE = Path(__file__).parent
REPORT_PATH = HERE / "retrieval_benchmark_report.json"

CONFIGS: List[Tuple[str, Tuple[str, ...], bool]] = [
    ("dense_only", ("dense",), True),
    ("bm25_only", ("bm25",), True),
    ("hybrid_rrf", ("bm25", "dense"), True),
    ("hybrid_rrf_no_normalization", ("bm25", "dense"), False),
]


def build_session(provider) -> Tuple[Session, Dict[str, str]]:
    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    corpus = json.loads((HERE / "retrieval_corpus.json").read_text(encoding="utf-8"))
    title_to_key = {}
    institutions = {}
    for spec in corpus["documents"]:
        institution = institutions.get(spec["institution"])
        if institution is None:
            institution = Institution(code=spec["institution"], name_fr=spec["institution"])
            institutions[spec["institution"]] = institution
            session.add(institution)
            session.flush()
        document = Document(
            title=spec["title"], institution_id=institution.id, source_type=spec["source_type"]
        )
        version = DocumentVersion(
            document=document, file_path=f"{spec['key']}.pdf", version_number=1, is_active=True
        )
        session.add_all([document, version])
        session.flush()
        title_to_key[spec["title"]] = spec["key"]
        pages = [ExtractedPage(page_number=index + 1, text=text) for index, text in enumerate(spec["pages"])]
        chunks = chunk_pages(pages, chunk_size=600, chunk_overlap=80)
        vectors = provider.embed([chunk.content for chunk in chunks]) if chunks else []
        for chunk, vector in zip(chunks, vectors):
            session.add(
                DocumentChunk(
                    document_version_id=version.id,
                    chunk_index=chunk.chunk_index,
                    content=chunk.content,
                    page_number=chunk.page_number,
                    vecteur=vector,
                )
            )
    session.commit()
    return session, title_to_key


def relevant_chunk_ids(session: Session, title_to_key: Dict[str, str], relevant: List[str]) -> Set[int]:
    wanted = {(key, int(page)) for key, page in (entry.split(":") for entry in relevant)}
    ids = set()
    rows = session.execute(
        select(DocumentChunk.id, DocumentChunk.page_number, Document.title).join(
            DocumentVersion, DocumentChunk.document_version_id == DocumentVersion.id
        ).join(Document, DocumentVersion.document_id == Document.id)
    ).all()
    for chunk_id, page_number, title in rows:
        if (title_to_key.get(title), page_number) in wanted:
            ids.add(chunk_id)
    return ids


def run_benchmark() -> Dict:
    provider = get_embedding_provider()
    session, title_to_key = build_session(provider)
    queries = json.loads((HERE / "retrieval_queries.json").read_text(encoding="utf-8"))
    report = {
        "provider": provider.name,
        "embedding_dim": provider.dim,
        "queries": len(queries),
        "configs": {},
        "note": (
            "Mesures réelles produites par eval.retrieval_benchmark. Avec le provider mock, "
            "le dense mesure un recouvrement de tokens, pas une sémantique cross-lingue : "
            "relancer avec EMBEDDING_PROVIDER=bge-m3 pour les mesures sémantiques."
        ),
    }
    for name, methods, use_normalization in CONFIGS:
        recalls, mrrs, latencies = [], [], []
        per_query = []
        for spec in queries:
            relevant = relevant_chunk_ids(session, title_to_key, spec["relevant"])
            start = time.perf_counter()
            results = retrieve(
                session,
                spec["query"],
                provider,
                k=5,
                methods=methods,
                use_normalization=use_normalization,
            )
            latencies.append((time.perf_counter() - start) * 1000.0)
            found = [result.chunk_id for result in results]
            first_hit = next((rank for rank, cid in enumerate(found, 1) if cid in relevant), None)
            recalls.append(1.0 if first_hit else 0.0)
            mrrs.append(1.0 / first_hit if first_hit else 0.0)
            per_query.append({"query": spec["query"], "lang": spec["lang"], "hit": bool(first_hit), "rank": first_hit})
        report["configs"][name] = {
            "recall@5": round(mean(recalls), 3),
            "mrr": round(mean(mrrs), 3),
            "latency_ms_avg": round(mean(latencies), 1),
            "per_query": per_query,
        }

    subset_langs = {"tn", "arabizi", "ar"}
    before_after = {}
    for label, config_name in (
        ("avant_sans_normalisation", "hybrid_rrf_no_normalization"),
        ("apres_normalisation_alias", "hybrid_rrf"),
    ):
        entries = [
            entry
            for entry, spec in zip(report["configs"][config_name]["per_query"], queries)
            if spec["lang"] in subset_langs
        ]
        before_after[label] = {
            "queries": len(entries),
            "recall@5": round(mean([1.0 if entry["hit"] else 0.0 for entry in entries]), 3),
            "mrr": round(mean([1.0 / entry["rank"] if entry["rank"] else 0.0 for entry in entries]), 3),
            "per_query": entries,
        }
    report["tunisian_subset_before_after"] = before_after

    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    import sys

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    output = run_benchmark()
    print(f"provider={output['provider']} dim={output['embedding_dim']} queries={output['queries']}")
    for config, metrics in output["configs"].items():
        print(
            f"{config:32s} recall@5={metrics['recall@5']:.3f} "
            f"mrr={metrics['mrr']:.3f} latency={metrics['latency_ms_avg']:.1f}ms"
        )
    print("--- sous-ensemble tunisien (tn + arabizi + ar) : avant/après normalisation ---")
    for label, metrics in output["tunisian_subset_before_after"].items():
        print(f"{label:32s} recall@5={metrics['recall@5']:.3f} mrr={metrics['mrr']:.3f} ({metrics['queries']} requêtes)")
        for entry in metrics["per_query"]:
            print(f"    rank={entry['rank'] or '-'} hit={int(entry['hit'])} {entry['query']}")
