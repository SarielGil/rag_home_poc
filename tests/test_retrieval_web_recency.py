import pandas as pd

from src.retrieval import RetrievalSystem


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


def test_web_results_prioritize_latest_dates(monkeypatch):
    payload = {
        "web": {
            "results": [
                {
                    "title": "Older incident",
                    "description": "Attack disclosed on 2024-01-03",
                    "url": "https://example.com/old",
                },
                {
                    "title": "Newest incident",
                    "description": "Attack disclosed on 2025-06-10",
                    "url": "https://example.com/new",
                },
                {
                    "title": "No date incident",
                    "description": "No explicit date in text",
                    "url": "https://example.com/none",
                },
            ]
        }
    }

    monkeypatch.setenv("BRAVE_API_KEY", "test_key")
    monkeypatch.setattr(
        "src.retrieval.requests.get",
        lambda *args, **kwargs: _FakeResponse(payload),
    )

    retriever = RetrievalSystem(data=pd.DataFrame())
    docs = retriever.search_web("latest finance attacks", num_results=3)

    assert len(docs) == 3
    assert docs[0]["title"] == "Newest incident"
    assert docs[1]["title"] == "Older incident"
    assert docs[2]["title"] == "No date incident"
    assert docs[0]["published_date"]
    assert docs[1]["published_date"]
    assert docs[2]["published_date"] == ""


def test_web_results_use_explicit_metadata_date(monkeypatch):
    payload = {
        "web": {
            "results": [
                {
                    "title": "Metadata dated",
                    "description": "text without explicit date",
                    "url": "https://example.com/meta",
                    "page_age": "2025-11-01T09:30:00Z",
                }
            ]
        }
    }

    monkeypatch.setenv("BRAVE_API_KEY", "test_key")
    monkeypatch.setattr(
        "src.retrieval.requests.get",
        lambda *args, **kwargs: _FakeResponse(payload),
    )

    retriever = RetrievalSystem(data=pd.DataFrame())
    docs = retriever.search_web("finance incidents", num_results=1)

    assert len(docs) == 1
    assert docs[0]["title"] == "Metadata dated"
    assert docs[0]["published_date"].startswith("2025-11-01")


def test_web_search_passes_freshness_param(monkeypatch):
    payload = {"web": {"results": []}}
    seen = {}

    def _fake_get(*args, **kwargs):
        seen["params"] = kwargs.get("params", {})
        return _FakeResponse(payload)

    monkeypatch.setenv("BRAVE_API_KEY", "test_key")
    monkeypatch.setattr("src.retrieval.requests.get", _fake_get)

    retriever = RetrievalSystem(data=pd.DataFrame())
    retriever.search_web("latest attacks", num_results=5, freshness="pw")

    assert seen["params"]["freshness"] == "pw"


def test_web_search_uses_news_endpoint(monkeypatch):
    payload = {"results": []}
    seen = {}

    def _fake_get(url, *args, **kwargs):
        seen["url"] = url
        return _FakeResponse(payload)

    monkeypatch.setenv("BRAVE_API_KEY", "test_key")
    monkeypatch.setattr("src.retrieval.requests.get", _fake_get)

    retriever = RetrievalSystem(data=pd.DataFrame())
    retriever.search_web("finance attacks", num_results=5)

    assert seen["url"] == "https://api.search.brave.com/res/v1/news/search"


def test_web_search_filters_to_custom_freshness_range(monkeypatch):
    payload = {
        "results": [
            {
                "title": "Inside quarter",
                "description": "Attack disclosed on 2025-11-10",
                "url": "https://example.com/in",
            },
            {
                "title": "Outside quarter",
                "description": "Attack disclosed on 2026-01-10",
                "url": "https://example.com/out",
            },
            {
                "title": "Undated",
                "description": "No explicit date in text",
                "url": "https://example.com/none",
            },
        ]
    }

    monkeypatch.setenv("BRAVE_API_KEY", "test_key")
    monkeypatch.setattr("src.retrieval.requests.get", lambda *args, **kwargs: _FakeResponse(payload))

    retriever = RetrievalSystem(data=pd.DataFrame())
    docs = retriever.search_web("finance attacks", num_results=5, freshness="2025-10-01to2025-12-31")

    assert [doc["title"] for doc in docs] == ["Inside quarter"]
