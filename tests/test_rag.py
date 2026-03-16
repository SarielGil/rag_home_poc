import pandas as pd
from datetime import date

from src.generator import ReportGenerator
from src.rag import RAGConfig, RAGSystem
from src.retrieval import RetrievalSystem


def _sample_df():
    return pd.DataFrame(
        {
            "Id": ["1", "2", "3"],
            "Summary": [
                "Finance sector ransomware attack against payment provider",
                "Healthcare records exposure in hospital network",
                "Industrial manufacturing supply chain compromise",
            ],
            "Date": ["2025-10-01", "2025-10-02", "2025-10-03"],
            "Source": ["s1", "s2", "s3"],
            "Locations": ["US", "UK", "DE"],
            "Quarter": ["2025Q4", "2025Q4", "2025Q4"],
        }
    )


def test_rag_retrieve_local():
    retriever = RetrievalSystem(data=_sample_df())
    rag = RAGSystem(retriever=retriever, generator=ReportGenerator())
    cfg = RAGConfig(data_source="local", retrieval_method="bm25", top_k=2, candidate_pool_size=3, rerank=True)
    docs = rag.retrieve("finance payment breach", cfg)
    assert len(docs) >= 1
    assert isinstance(docs[0], dict)


def test_rag_answer_without_gemini_key():
    retriever = RetrievalSystem(data=_sample_df())
    rag = RAGSystem(retriever=retriever, generator=ReportGenerator())
    cfg = RAGConfig(data_source="local", retrieval_method="bm25", top_k=2, candidate_pool_size=3, rerank=True)
    out = rag.answer_question("What happened in finance?", cfg)
    assert "answer" in out
    assert "context_docs" in out
    assert len(out["context_docs"]) > 0


def test_rag_web_merge_by_url():
    retriever = RetrievalSystem(data=_sample_df())
    retriever.search_web = lambda query, num_results=5, freshness="", result_filters="": [
        {"title": "T1", "summary": "alpha breach details", "url": "https://x.test/a", "source": "Brave Web Search"},
        {"title": "T2", "summary": "beta update for same story", "url": "https://x.test/a", "source": "Brave Web Search"},
        {"title": "T3", "summary": "independent article", "url": "https://x.test/b", "source": "Brave Web Search"},
    ]
    rag = RAGSystem(retriever=retriever, generator=ReportGenerator())
    cfg = RAGConfig(
        data_source="web",
        top_k=5,
        candidate_pool_size=5,
        rerank=False,
        web_dedup_strategy="merge_by_url",
        strict_relevance=False,
    )
    docs = rag.retrieve("finance cyber", cfg)
    assert len(docs) == 2
    merged = [d for d in docs if d.get("url") == "https://x.test/a"][0]
    assert int(merged.get("merged_items", 1)) == 2
    assert "alpha" in str(merged.get("summary", ""))
    assert "beta" in str(merged.get("summary", ""))


def test_rag_web_freshness_auto_and_explicit():
    retriever = RetrievalSystem(data=_sample_df())
    calls = []

    def _fake_web(query, num_results=5, freshness="", result_filters=""):
        calls.append({"query": query, "freshness": freshness, "num_results": num_results, "result_filters": result_filters})
        return [{"title": "x", "summary": "y", "url": "https://x.test"}]

    retriever.search_web = _fake_web
    rag = RAGSystem(retriever=retriever, generator=ReportGenerator())

    # auto -> infer week for "latest/recent"
    cfg_auto = RAGConfig(data_source="web", top_k=1, candidate_pool_size=1, rerank=False, web_freshness="auto")
    rag.retrieve("latest finance cyber incidents", cfg_auto)
    assert calls[-1]["freshness"] == "pw"

    # explicit should pass through
    cfg_explicit = RAGConfig(data_source="web", top_k=1, candidate_pool_size=1, rerank=False, web_freshness="pd")
    rag.retrieve("finance incidents", cfg_explicit)
    assert calls[-1]["freshness"] == "pd"


def test_rag_web_freshness_last_quarter_default():
    retriever = RetrievalSystem(data=_sample_df())
    calls = []

    def _fake_web(query, num_results=5, freshness="", result_filters=""):
        calls.append({"query": query, "freshness": freshness, "num_results": num_results, "result_filters": result_filters})
        return [{"title": "x", "summary": "y", "url": "https://x.test"}]

    retriever.search_web = _fake_web
    rag = RAGSystem(retriever=retriever, generator=ReportGenerator())

    cfg_default = RAGConfig(data_source="web", top_k=1, candidate_pool_size=1, rerank=False)
    rag.retrieve("finance incidents", cfg_default)

    expected = RAGSystem._last_completed_quarter_range()
    actual = calls[-1]["freshness"]
    assert actual == expected


def test_last_completed_quarter_range_helper():
    assert RAGSystem._last_completed_quarter_range(today=date(2026, 3, 13)) == "2025-10-01to2025-12-31"
    assert RAGSystem._last_completed_quarter_range(today=date(2026, 7, 5)) == "2026-04-01to2026-06-30"


def test_rag_multilingual_fallback_translation():
    retriever = RetrievalSystem(data=_sample_df())
    generator = ReportGenerator()
    rag = RAGSystem(retriever=retriever, generator=generator)

    calls = {"queries": []}

    def fake_search_local(query, top_k=5, method="hybrid"):
        calls["queries"].append(query)
        if "finance payment breach" in query.lower():
            return retriever._search_bm25("finance payment breach", top_k)
        return []

    retriever.search_local = fake_search_local
    generator.translate_to_english = lambda text: "finance payment breach"

    cfg = RAGConfig(data_source="local", retrieval_method="bm25", top_k=2, candidate_pool_size=3, rerank=False)
    docs = rag.retrieve("מה קורה עם מתקפות פיננסיות?", cfg)

    assert len(docs) > 0
    assert len(calls["queries"]) >= 2


def test_rag_question_uses_rewrite_and_sector_hint():
    retriever = RetrievalSystem(data=_sample_df())
    generator = ReportGenerator()
    rag = RAGSystem(retriever=retriever, generator=generator)

    calls = {"queries": []}

    def fake_search_local(query, top_k=5, method="hybrid"):
        calls["queries"].append(query)
        # return one doc for any query to keep flow simple
        return [retriever.data_store[0]]

    retriever.search_local = fake_search_local
    seen_rewrite_hints = []

    def _rewrite(question, sector_hint=""):
        seen_rewrite_hints.append(sector_hint)
        return "rewritten cyber finance query"

    generator.rewrite_retrieval_query = _rewrite

    cfg = RAGConfig(
        data_source="local",
        retrieval_method="bm25",
        top_k=2,
        candidate_pool_size=3,
        rerank=False,
        question_rewrite=True,
        sector_hint="Finance and Insurance",
        strict_relevance=False,
    )

    out = rag.answer_question("What is happening in finance now?", cfg)
    assert len(out["context_docs"]) > 0
    assert any("Finance and Insurance" in q for q in calls["queries"])
    assert any("rewritten cyber finance query" in q for q in calls["queries"])
    assert any(h == "Finance and Insurance" for h in seen_rewrite_hints)


def test_rag_strict_relevance_returns_empty_for_no_match():
    retriever = RetrievalSystem(data=_sample_df())
    rag = RAGSystem(retriever=retriever, generator=ReportGenerator())
    cfg = RAGConfig(
        data_source="local",
        retrieval_method="hybrid",
        top_k=3,
        candidate_pool_size=6,
        rerank=True,
        strict_relevance=True,
    )
    docs = rag.retrieve("quantum banana llama nebula", cfg)
    assert docs == []


def test_sector_report_returns_explicit_no_sector_evidence_message():
    retriever = RetrievalSystem(data=_sample_df())
    rag = RAGSystem(retriever=retriever, generator=ReportGenerator())
    cfg = RAGConfig(
        data_source="local",
        retrieval_method="bm25",
        top_k=3,
        candidate_pool_size=6,
        rerank=False,
        strict_relevance=False,
    )
    out = rag.generate_sector_report("Mining, Quarrying, and Oil and Gas Extraction", cfg)
    assert "No sector-specific evidence was found" in out["report"]
    assert "sector_evidence_missing" in out["report"]


def test_qa_returns_explicit_no_sector_evidence_message():
    retriever = RetrievalSystem(data=_sample_df())
    rag = RAGSystem(retriever=retriever, generator=ReportGenerator())

    # Force retrieval to return off-sector docs so sector-evidence guard is exercised.
    retriever.search_local = lambda query, top_k=5, method="hybrid": [retriever.data_store[0], retriever.data_store[1]]

    cfg = RAGConfig(
        data_source="local",
        retrieval_method="bm25",
        top_k=2,
        candidate_pool_size=4,
        rerank=False,
        strict_relevance=False,
        sector_hint="Mining, Quarrying, and Oil and Gas Extraction",
    )
    out = rag.answer_question("What happened in mining sector this quarter?", cfg)
    assert "No sector-specific evidence found" in out["answer"]
    assert "sector_evidence_missing" in out["answer"]


def test_free_question_does_not_force_sector_constraint():
    retriever = RetrievalSystem(data=_sample_df())
    generator = ReportGenerator()
    rag = RAGSystem(retriever=retriever, generator=generator)

    calls = {"queries": []}
    rewrite_hints = []

    def fake_search_local(query, top_k=5, method="hybrid"):
        calls["queries"].append(query)
        return [retriever.data_store[0], retriever.data_store[1]]

    retriever.search_local = fake_search_local
    generator.rewrite_retrieval_query = lambda question, sector_hint="": rewrite_hints.append(sector_hint) or "rewritten free query"
    generator.answer_question = lambda question, context_docs, is_web=False: "ok"

    cfg = RAGConfig(
        data_source="local",
        retrieval_method="bm25",
        top_k=2,
        candidate_pool_size=4,
        rerank=False,
        strict_relevance=False,
        question_rewrite=True,
        sector_hint="Finance and Insurance",
    )
    out = rag.answer_question("show major ransomware groups and victims", cfg)
    assert out["answer"] == "ok"
    assert not any("Finance and Insurance" in q for q in calls["queries"])
    assert all(h == "" for h in rewrite_hints)
