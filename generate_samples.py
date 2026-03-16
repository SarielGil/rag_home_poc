from __future__ import annotations

from pathlib import Path

import pandas as pd

from src.generator import ReportGenerator
from src.paths import CLEANED_DATA_PATH, REPORTS_DIR
from src.rag import RAGConfig, RAGSystem
from src.retrieval import RetrievalSystem


def generate_and_save(rag: RAGSystem, sector: str, output_path: Path, cfg: RAGConfig) -> None:
    print(f"Generating report for sector: {sector}")
    out = rag.generate_sector_report(sector=sector, config=cfg)
    report = out["report"]
    docs = out["context_docs"]
    output_path.write_text(report.rstrip() + "\n", encoding="utf-8")
    print(f"Saved: {output_path} (context_docs={len(docs)})")


def main() -> None:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    data_path = CLEANED_DATA_PATH
    if not data_path.exists():
        raise FileNotFoundError(f"{data_path} not found. Run data pipeline first.")

    df = pd.read_csv(data_path)
    retriever = RetrievalSystem(data=df)
    generator = ReportGenerator()
    rag = RAGSystem(retriever=retriever, generator=generator)

    if not generator.client:
        raise RuntimeError("Gemini API key/SDK not configured. Cannot generate sample reports.")

    cfg = RAGConfig(
        data_source="local",
        retrieval_method="bm25",
        top_k=10,
        candidate_pool_size=20,
        rerank=True,
    )

    generate_and_save(rag, "Finance and Insurance", REPORTS_DIR / "finance_report.md", cfg)
    generate_and_save(rag, "Health Care and Social Assistance", REPORTS_DIR / "healthcare_report.md", cfg)


if __name__ == "__main__":
    main()
