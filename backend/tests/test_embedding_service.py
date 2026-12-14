"""Tests for the embedding providers (SA-43)."""

import math

import pytest

from config.settings import settings
from services.embedding_service import MockEmbeddingProvider, get_embedding_provider


def cosine(a, b):
    return sum(x * y for x, y in zip(a, b))


def test_mock_provider_is_deterministic_and_normalized():
    provider = MockEmbeddingProvider(dim=128)
    first = provider.embed(["frais de scolarité IIT"])[0]
    second = provider.embed(["frais de scolarité IIT"])[0]
    assert first == second
    assert len(first) == 128
    assert math.sqrt(sum(x * x for x in first)) == pytest.approx(1.0)


def test_mock_provider_matches_shared_tokens():
    provider = MockEmbeddingProvider(dim=256)
    base, close, far = provider.embed(
        [
            "frais de scolarité licence informatique",
            "frais de scolarité licence gestion",
            "campus jardin restaurant horaires",
        ]
    )
    assert cosine(base, close) > cosine(base, far)


def test_provider_dim_defaults_to_settings():
    assert get_embedding_provider("mock").dim == settings.embedding_dim


def test_unknown_provider_rejected():
    with pytest.raises(ValueError):
        get_embedding_provider("openai-ada")
