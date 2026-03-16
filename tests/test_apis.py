import os

import pandas as pd
import pytest

from src.generator import ReportGenerator
from src.retrieval import RetrievalSystem


def test_retrieval_system_bm25_smoke():
    data = pd.DataFrame(
        {
            "Id": ["1", "2"],
            "Summary": [
                "Finance sector breach involving credit cards.",
                "Healthcare system ransomware attack.",
            ],
            "Date": ["2024-01-01", "2024-01-02"],
            "Source": ["SiteA", "SiteB"],
            "Locations": ["US", "UK"],
        }
    )
    retriever = RetrievalSystem(data=data)
    results = retriever.search_local("Finance breach", method="bm25", top_k=1)
    assert len(results) == 1
    assert results[0]["Id"] == "1"


def test_retrieval_empty_data():
    retriever = RetrievalSystem(data=None)
    assert retriever.search_local("test") == []


@pytest.mark.skipif(not os.getenv("BRAVE_API_KEY"), reason="BRAVE_API_KEY not set")
def test_brave_api_smoke():
    retriever = RetrievalSystem(data=pd.DataFrame())
    res = retriever.search_web("cyber threat intelligence", num_results=2)
    assert isinstance(res, list)


@pytest.mark.skipif(not os.getenv("COHERE_API_KEY"), reason="COHERE_API_KEY not set")
def test_cohere_dense_smoke():
    data = pd.DataFrame(
        {
            "Id": ["1", "2"],
            "Summary": ["bank credential theft campaign", "hospital ransomware activity"],
            "Date": ["2024-01-01", "2024-01-02"],
            "Source": ["a", "b"],
            "Locations": ["US", "UK"],
        }
    )
    retriever = RetrievalSystem(data=data)
    res = retriever.search_local("banking attacks", method="dense", top_k=1)
    assert isinstance(res, list)


@pytest.mark.skipif(not os.getenv("GEMINI_API_KEY"), reason="GEMINI_API_KEY not set")
def test_gemini_generation_smoke():
    gen = ReportGenerator()
    txt = gen.generate_report(
        sector="Finance",
        context_docs=[
            {
                "Id": "1",
                "Date": "2024-01-01",
                "Summary": "Finance org hit by ransomware",
                "Source": "site1",
                "Locations": "US",
            }
        ],
        is_web=False,
    )
    assert isinstance(txt, str)
    assert len(txt) > 0
