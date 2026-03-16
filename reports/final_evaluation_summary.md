# Final Evaluation Summary

## Run Date
2026-03-12

## Data Pipeline Results
Source: `data (4).csv`

- total input rows: 5371
- cleaned output rows: 3515
- full duplicates removed: 229
- duplicate IDs removed: 1
- rows with missing locations in raw: 1216
- target quarter kept: `2025Q4`

Source file: `cleaning_report.csv`

## Retrieval + RAG Status
- retrieval modes implemented: BM25, dense, hybrid
- source toggle implemented: local dataset / Brave web
- RAG pipeline implemented: retrieve -> dedupe/rerank -> generate
- UI wired to RAG config controls (retrieval method, candidate pool, rerank, web dedup strategy)

## Report Comparison Snapshot
From `report_comparison.md`:
- heuristic comparison score: **85.5/100**
- RAG output is structurally aligned with sample style.
- Incident-level sections are present (date, attacker, attack type, affected org, summary, reference).
- Remaining gap is mostly coverage depth and category diversity vs sample report.

## Deliverable Reports (Regenerated)
- `finance_report.md`
- `healthcare_report.md`

Both were regenerated from the current code path with the latest report format.

## What Is Complete
1. Executable source code with cleaned pipeline, retrieval stack, RAG core, and Streamlit UI.
2. README setup/run guidance.
3. Two example output reports.
4. Design docs for retrieval/agent architecture and evaluation framework.
5. Tests and notebooks for EDA, retrieval POC, and report alignment analysis.

## Remaining Improvement Areas
1. Increase retrieval breadth and category-balanced evidence selection.
2. Add stricter claim-to-evidence validation in generation.
3. Build a stronger labeled benchmark set for retrieval quality.
