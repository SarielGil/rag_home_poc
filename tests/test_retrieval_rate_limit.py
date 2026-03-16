import pandas as pd

from src.retrieval import RetrievalSystem


class _FakeTooManyRequestsError(Exception):
    pass


def test_embed_with_retry_on_too_many_requests(monkeypatch):
    retriever = RetrievalSystem(data=pd.DataFrame())

    class FakeClient:
        def __init__(self):
            self.calls = 0

        def embed(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                raise _FakeTooManyRequestsError("Too many requests")

            class _Resp:
                embeddings = [[0.1, 0.2]]

            return _Resp()

    retriever.cohere_client = FakeClient()

    # Match production behavior by class name check.
    _FakeTooManyRequestsError.__name__ = "TooManyRequestsError"
    monkeypatch.setattr("src.retrieval.time.sleep", lambda _: None)

    resp = retriever._embed_with_retry(texts=["test"], input_type="search_query")
    assert resp.embeddings
    assert retriever.cohere_client.calls == 2
