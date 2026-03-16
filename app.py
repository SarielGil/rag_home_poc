import logging

import pandas as pd
import streamlit as st

from src.data_pipeline import clean_data_with_report
from src.generator import ReportGenerator
from src.naics_data import NAICS_SECTORS
from src.paths import CLEANED_DATA_PATH, CLEANING_REPORT_PATH, RAW_DATA_PATH
from src.rag import RAGConfig, RAGSystem
from src.retrieval import RetrievalSystem

st.set_page_config(page_title="CTI Sector Report Generator", layout="wide")
st.title("CTI Sector Report System")
logging.basicConfig(level=logging.INFO, format="%(levelname)s:%(name)s:%(message)s")

APP_CACHE_VERSION = "2026-03-13-ui-fixed-model-v1"


@st.cache_resource
def load_system(cache_version: str):
    _ = cache_version
    try:
        df = pd.read_csv(CLEANED_DATA_PATH)
    except FileNotFoundError:
        df, _ = clean_data_with_report(
            str(RAW_DATA_PATH),
            output_path=str(CLEANED_DATA_PATH),
            report_path=str(CLEANING_REPORT_PATH),
        )

    retriever = RetrievalSystem(data=df)
    generator = ReportGenerator()
    rag = RAGSystem(retriever=retriever, generator=generator)
    return rag, df


rag, df = load_system(APP_CACHE_VERSION)
st.sidebar.success(f"Loaded {len(df)} local threat items")
st.sidebar.caption(f"Generation model: {rag.generator.model_name}")
st.sidebar.caption(f"Dense retrieval available: {bool(rag.retriever.cohere_client and rag.retriever.qdrant)}")
if st.sidebar.button("Reload System Cache"):
    st.cache_resource.clear()
    st.rerun()

st.sidebar.header("Configuration")
data_source = st.sidebar.radio("Data Source", ["Local Dataset", "Web Search (Brave)"])
search_method = "hybrid"
web_dedup_strategy = "keep_first"
web_freshness = "last_q"
if data_source == "Local Dataset":
    search_method = st.sidebar.selectbox("Local Search Method", ["hybrid", "dense", "bm25"])
    if search_method in {"hybrid", "dense"} and not (rag.retriever.cohere_client and rag.retriever.qdrant):
        st.sidebar.warning("Dense/hybrid requested but embeddings are unavailable; fallback to BM25 will be used.")
else:
    web_dedup_strategy = st.sidebar.selectbox(
        "Web Duplicate Handling",
        ["keep_first", "merge_by_url"],
        help="keep_first keeps first hit per URL/title. merge_by_url merges same URL summaries into one item.",
    )
    web_freshness = st.sidebar.selectbox(
        "Web Freshness",
        ["last_q", "auto", "pd", "pw", "pm", "py", "none"],
        help="last_q uses last completed calendar quarter. auto infers from query text.",
    )
num_results = st.sidebar.slider("Retrieved context items", 3, 15, 6)
candidate_pool_size = st.sidebar.slider("Candidate pool size", 6, 30, 18, step=3)
rerank = st.sidebar.checkbox("Enable rerank step", value=True)
strict_relevance = st.sidebar.checkbox("Strict relevance filter (allow empty)", value=True)
question_rewrite = st.sidebar.checkbox("Question Query Rewrite", value=True)

st.sidebar.markdown("---")
sector_options = [f"{code} - {name}" for code, name in NAICS_SECTORS.items()]
selected = st.sidebar.selectbox("NAICS Sector", sector_options, index=9)
sector_code, sector_name = selected.split(" - ", 1)
st.sidebar.caption(f"Sector code: {sector_code}")

rag_config = RAGConfig(
    data_source="web" if data_source == "Web Search (Brave)" else "local",
    retrieval_method=search_method,
    top_k=num_results,
    candidate_pool_size=candidate_pool_size,
    rerank=rerank,
    strict_relevance=strict_relevance,
    web_dedup_strategy=web_dedup_strategy,
    web_freshness=web_freshness,
    question_rewrite=question_rewrite,
    sector_hint=sector_name,
)

if data_source == "Web Search (Brave)":
    st.sidebar.caption("Web retrieved fields: title, summary, url, source, merged_items (if merged).")


def run_report_with_fallback(sector: str, cfg: RAGConfig):
    out = rag.generate_sector_report(sector=sector, config=cfg)
    if out["context_docs"]:
        return out, "primary"

    # Fallback path when no context is returned.
    if cfg.data_source == "web":
        local_cfg = RAGConfig(
            data_source="local",
            retrieval_method="bm25",
            top_k=cfg.top_k,
            candidate_pool_size=cfg.candidate_pool_size,
            rerank=cfg.rerank,
            strict_relevance=cfg.strict_relevance,
            question_rewrite=cfg.question_rewrite,
            web_freshness=cfg.web_freshness,
            sector_hint=cfg.sector_hint,
        )
        out2 = rag.generate_sector_report(sector=sector, config=local_cfg)
        if out2["context_docs"]:
            return out2, "fallback:web_to_local_bm25"
    elif cfg.retrieval_method != "bm25":
        bm25_cfg = RAGConfig(
            data_source="local",
            retrieval_method="bm25",
            top_k=cfg.top_k,
            candidate_pool_size=cfg.candidate_pool_size,
            rerank=cfg.rerank,
            strict_relevance=cfg.strict_relevance,
            question_rewrite=cfg.question_rewrite,
            web_freshness=cfg.web_freshness,
            sector_hint=cfg.sector_hint,
        )
        out2 = rag.generate_sector_report(sector=sector, config=bm25_cfg)
        if out2["context_docs"]:
            return out2, "fallback:method_to_bm25"

    return out, "none"


def run_qa_with_fallback(question: str, cfg: RAGConfig):
    out = rag.answer_question(question=question, config=cfg)
    if out["context_docs"]:
        return out, "primary"

    if cfg.data_source == "web":
        local_cfg = RAGConfig(
            data_source="local",
            retrieval_method="bm25",
            top_k=cfg.top_k,
            candidate_pool_size=cfg.candidate_pool_size,
            rerank=cfg.rerank,
            strict_relevance=cfg.strict_relevance,
            question_rewrite=cfg.question_rewrite,
            web_freshness=cfg.web_freshness,
            sector_hint=cfg.sector_hint,
        )
        out2 = rag.answer_question(question=question, config=local_cfg)
        if out2["context_docs"]:
            return out2, "fallback:web_to_local_bm25"
    elif cfg.retrieval_method != "bm25":
        bm25_cfg = RAGConfig(
            data_source="local",
            retrieval_method="bm25",
            top_k=cfg.top_k,
            candidate_pool_size=cfg.candidate_pool_size,
            rerank=cfg.rerank,
            strict_relevance=cfg.strict_relevance,
            question_rewrite=cfg.question_rewrite,
            web_freshness=cfg.web_freshness,
            sector_hint=cfg.sector_hint,
        )
        out2 = rag.answer_question(question=question, config=bm25_cfg)
        if out2["context_docs"]:
            return out2, "fallback:method_to_bm25"

    return out, "none"

st.subheader(f"Sector: {sector_name}")
if st.button("Generate", type="primary"):
    with st.spinner("Retrieving and generating..."):
        out, mode = run_report_with_fallback(sector=sector_name, cfg=rag_config)
        context_docs = out["context_docs"]
        report = out["report"]

        if not context_docs:
            st.error("No context retrieved. Check data/API keys.")
            with st.expander("Debug diagnostics"):
                st.json(
                    {
                        "mode": mode,
                        "data_source": rag_config.data_source,
                        "retrieval_method": rag_config.retrieval_method,
                        "top_k": rag_config.top_k,
                        "candidate_pool_size": rag_config.candidate_pool_size,
                        "dense_available": bool(rag.retriever.cohere_client and rag.retriever.qdrant),
                        "brave_key_configured": bool(rag.retriever.brave_api_key),
                        "local_docs_indexed": len(rag.retriever.data_store),
                    }
                )
        else:
            if mode != "primary":
                st.warning(f"Primary retrieval returned no context. Used {mode}.")
            st.markdown(report)
            with st.expander("Retrieved context"):
                if rag_config.data_source == "web":
                    for i, d in enumerate(context_docs, start=1):
                        title = d.get("title", "Web Result")
                        url = d.get("url", "")
                        summary = d.get("summary", "")
                        if url:
                            st.markdown(f"{i}. [{title}]({url})")
                        else:
                            st.markdown(f"{i}. {title}")
                        if summary:
                            st.caption(summary)
                else:
                    st.json(context_docs)
