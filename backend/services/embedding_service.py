"""Embedding generation (SA-43). Target model: BGE-M3 (1024 dims).

The mock provider is deterministic and token-overlap based so the whole
pipeline (and the retrieval benchmarks) can run offline without downloading
model weights; switch with EMBEDDING_PROVIDER=bge-m3 once
`sentence-transformers` is installed.
"""

import hashlib
import random
from typing import Dict, List, Protocol

from config.settings import settings


class EmbeddingProvider(Protocol):
    name: str
    dim: int

    def embed(self, texts: List[str]) -> List[List[float]]:
        ...


class MockEmbeddingProvider:
    name = "mock"

    def __init__(self, dim: int = settings.embedding_dim):
        self.dim = dim

    def _token_vector(self, token: str) -> List[float]:
        seed = hashlib.sha256(token.encode("utf-8")).hexdigest()
        rng = random.Random(seed)
        return [rng.gauss(0.0, 1.0) for _ in range(self.dim)]

    def embed(self, texts: List[str]) -> List[List[float]]:
        vectors = []
        for text in texts:
            accumulator = [0.0] * self.dim
            for token in set(text.lower().split()):
                token_vector = self._token_vector(token)
                accumulator = [a + b for a, b in zip(accumulator, token_vector)]
            norm = sum(value * value for value in accumulator) ** 0.5 or 1.0
            vectors.append([value / norm for value in accumulator])
        return vectors


class BGEM3Provider:
    name = "bge-m3"

    def __init__(self, model_name: str = settings.embedding_model_name):
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise RuntimeError(
                "sentence-transformers n'est pas installé: pip install sentence-transformers"
            ) from exc
        self._model = SentenceTransformer(model_name)
        self.dim = int(self._model.get_sentence_embedding_dimension())

    def embed(self, texts: List[str]) -> List[List[float]]:
        encoded = self._model.encode(list(texts), normalize_embeddings=True)
        return [row.tolist() for row in encoded]


_PROVIDERS: Dict[str, EmbeddingProvider] = {}


def get_embedding_provider(name: str = None) -> EmbeddingProvider:
    key = (name or settings.embedding_provider).strip().lower()
    if key not in _PROVIDERS:
        if key == "mock":
            _PROVIDERS[key] = MockEmbeddingProvider()
        elif key in ("bge-m3", "bge_m3", "sentence-transformers"):
            _PROVIDERS[key] = BGEM3Provider()
        else:
            raise ValueError(f"Provider d'embeddings inconnu: {key}")
    return _PROVIDERS[key]
