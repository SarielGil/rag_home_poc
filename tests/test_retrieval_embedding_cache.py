import os

import pandas as pd

import src.retrieval as retrieval_mod
from src.retrieval import RetrievalSystem


class _FakeQdrant:
    def __init__(self):
        self.exists = False
        self.upserts = 0

    def collection_exists(self, _name):
        return self.exists

    def delete_collection(self, _name):
        self.exists = False

    def create_collection(self, collection_name, vectors_config):  # noqa: ARG002
        self.exists = True

    def upsert(self, collection_name, points):  # noqa: ARG002
        self.exists = True
        self.upserts += 1


class _FakeEmbedResp:
    def __init__(self, n):
        self.embeddings = [[0.1] * 1024 for _ in range(n)]


class _CountingCohere:
    def __init__(self):
        self.calls = 0

    def embed(self, **kwargs):
        self.calls += 1
        return _FakeEmbedResp(len(kwargs["texts"]))


class _FailIfCalledCohere:
    def __init__(self):
        self.calls = 0

    def embed(self, **kwargs):  # noqa: ARG002
        self.calls += 1
        raise AssertionError("embed should not be called when cache is restored")


def test_embedding_cache_restores_without_recompute(tmp_path, monkeypatch):
    monkeypatch.setenv("RETRIEVAL_CACHE_DIR", str(tmp_path / "retrieval_cache"))

    # Force qdrant path through mocked init client regardless of installed package.
    monkeypatch.setattr(retrieval_mod, "qdrant_client", object())

    fake_qdrant = _FakeQdrant()
    monkeypatch.setattr(RetrievalSystem, "_init_qdrant_client", lambda self: fake_qdrant)

    df = pd.DataFrame(
        {
            "Id": ["a", "b", "c"],
            "Date": ["2025-10-01", "2025-10-02", "2025-10-03"],
            "Summary": ["one", "two", "three"],
        }
    )

    retriever = RetrievalSystem(data=pd.DataFrame())

    first_client = _CountingCohere()
    retriever.cohere_client = first_client
    retriever._index_data(df)
    assert first_client.calls == 1

    sig = retriever._build_index_signature(df)
    cache_path = retriever._embeddings_cache_path(sig)
    assert cache_path.exists()

    second_client = _FailIfCalledCohere()
    retriever.cohere_client = second_client
    retriever._index_data(df)
    assert second_client.calls == 0
