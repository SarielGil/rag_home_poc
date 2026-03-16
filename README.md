# CTI Sectoral Threat Report System

This project implements a PRD-aligned pipeline for:
- data quality auditing and cleaning
- retrieval (BM25, dense, hybrid)
- report generation for NAICS sectors (previous quarter)
- local-vs-web source toggling
- Streamlit UI + notebooks + tests

## Project Structure

- `src/data_pipeline.py`: cleaning pipeline, duplicate handling, quarter filtering, cleaning report
- `src/eda.py`: EDA summary builder
- `src/retrieval.py`: BM25 / dense / hybrid retrieval + Brave web retrieval
- `src/generator.py`: Gemini-based report generator
- `src/rag.py`: end-to-end RAG pipeline (retrieve, dedupe/rerank, generate)
- `src/paths.py`: canonical project paths for data/report locations
- `app.py`: Streamlit UI for sector report generation
- `tests/`: pipeline, retrieval, and API smoke tests
- `data/`: local private input/output folder for the dataset and cleaning artifacts
- `reports/`: generated reports and evaluation/design markdown artifacts
- `reports/submission/`: formal submission index and reproduction notes
- `assignments/`: local private folder for the assignment prompt and reference materials
- `notebooks/`: exploration, retrieval, QA, and report-alignment notebooks

## Repository Layout

```text
.
|-- app.py
|-- src/
|-- tests/
|-- data/
|   |-- raw_input.csv
|   |-- cleaned_data.csv
|   `-- cleaning_report.csv
|-- reports/
|   |-- finance_report.md
|   |-- healthcare_report.md
|   |-- final_evaluation_summary.md
|   |-- report_comparison.md
|   |-- design_retrieval_and_agents.md
|   |-- design_evaluation_framework.md
|   |-- retrieval_eval_judge.csv
|   |-- retrieval_eval_weak.csv
|   `-- submission/
|       `-- README.md
|-- assignments/
|   |-- reference_report.pdf
|   `-- assignment_prompt.docx
`-- notebooks/
```

## Environment Setup

### 1) Create virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 2) Install `uv` and dependencies

```bash
pip install uv
uv sync
```

If `uv` is unavailable, fallback:

```bash
pip install .
```

### 3) Configure API keys

```bash
cp .env.example .env
```

Set values in `.env`:

```env
GEMINI_API_KEY=...
GEMINI_MODEL=gemini-2.5-flash
COHERE_API_KEY=...
BRAVE_API_KEY=...
```

## Data Cleaning + EDA

Place your private files locally before running the pipeline:
- raw dataset: `data/raw_input.csv`
- assignment prompt: `assignments/assignment_prompt.docx`
- reference/sample report: `assignments/reference_report.pdf`

These paths are intentionally gitignored and are not meant to be uploaded to a public repository.

Generate cleaned data and report:

```bash
python -m src.data_pipeline --input "data/raw_input.csv" --output "data/cleaned_data.csv" --report "data/cleaning_report.csv" --quarter last
```

This keeps only the latest quarter in `data/cleaned_data.csv` (PRD-aligned).

Defaults in cleaning:
- normalized-summary duplicate removal is enabled (keeps latest by `Date`)
- emojis are stripped from stored text fields (`Summary`, `Source`, `Locations`)

To keep text duplicates, add:

```bash
python -m src.data_pipeline --input "data/raw_input.csv" --output "data/cleaned_data.csv" --report "data/cleaning_report.csv" --quarter last --keep-text-duplicates
```

Notebook walkthrough:

```bash
jupyter notebook notebooks/01_eda.ipynb
```

Current canonical data files:
- `data/raw_input.csv`: raw source dataset placed locally after clone
- `data/cleaned_data.csv`: cleaned dataset used by the app and local retrieval
- `data/cleaning_report.csv`: cleaning statistics for the current cleaned output

Compatibility note:
- the app also accepts the legacy filename `data/data (4).csv` if it exists locally, but the public README uses the generic path `data/raw_input.csv`.

## Run UI

```bash
streamlit run app.py
```

Inside UI you can:
- switch data source: `Local Dataset` / `Web Search (Brave)`
- choose retrieval method (`bm25`, `dense`, `hybrid`) when local
- enable strict relevance filtering (allows true no-result behavior)
- generate sector report

Web search behavior:
- web results are date-aware and prioritize latest events when dates can be extracted from metadata/text.
- Brave `freshness` filtering is supported (`last_q`, `pd`, `pw`, `pm`, `py`, custom range). Default is `last_q` (last completed calendar quarter).
- In UI, `auto` can still infer freshness from query terms like "latest", "today", "this week".
- Web retrieval now uses Brave News Search and enforces exact custom date ranges again in post-processing when a quarter range is supplied.

## Reranker (Current Behavior)

Reranking is implemented in `src/rag.py` (`RAGSystem._rerank_docs`) and is enabled by default.

- Local docs score:
  - `overlap`: token overlap between query and `Summary`
  - `recency`: date freshness score from `Date`
  - final score: `0.8 * overlap + 0.2 * recency`
- Web docs score:
  - `overlap`: token overlap between query and `title + summary`
  - `recency`: date freshness score from extracted web publish date
  - final score: `0.85 * overlap + 0.15 * recency`

Flow:
1. Retrieve candidate pool (`candidate_pool_size`)
2. Deduplicate
3. Rerank by score
4. Keep top `top_k` for generation

Notes:
- This is a lightweight heuristic reranker (fast, explainable).
- It is not a cross-encoder/LLM reranker yet.
- By default, strict relevance filtering is enabled to avoid returning unrelated context when no real match exists.
- Local retrieval now indexes combined field text (`Summary` + `Source` + `Locations` + inline fields such as `Sector`/`Industry` when present) instead of summary-only search.
- Generation also consumes an extracted evidence catalog from retrieved docs and prioritizes explicit field values (date, victim, attacker, sector, source, locations, attack type) with strict context-index references.
- If no sector evidence is found in retrieved context, report/Q&A return an explicit notice with `sector_evidence_missing` comment marker instead of generic sector content.

## Regenerate Example Reports

```bash
GEMINI_API_KEY=... python3 generate_samples.py
```

This refreshes:
- `reports/finance_report.md`
- `reports/healthcare_report.md`

Notes:
- Sample report generation requires Gemini because report writing is LLM-backed.
- `COHERE_API_KEY` is optional for this script because `generate_samples.py` currently uses local BM25 retrieval.
- The dataset does not include a native item title field, so local-dataset references are emitted as deterministic short titles derived from each item summary and inline victim/sector fields.

## Tests

```bash
uv run pytest -q
```

Notes:
- API smoke tests for Gemini/Cohere/Brave auto-skip when keys are missing.
- Core pipeline and BM25 tests run without external APIs.

Targeted verification used after the recent path/date refactors:

```bash
python3 -m compileall app.py generate_samples.py src tests
uv run pytest tests/test_rag.py tests/test_retrieval_web_recency.py
```

## Submission

Formal submission index:
- `reports/submission/README.md`

Primary submission artifacts:
- `reports/finance_report.md`
- `reports/healthcare_report.md`
- `reports/final_evaluation_summary.md`
- `reports/report_comparison.md`
- `reports/design_retrieval_and_agents.md`
- `reports/design_evaluation_framework.md`

Source materials:
- add your private local copies to:
  - `assignments/reference_report.pdf`
  - `assignments/assignment_prompt.docx`

## Deliverables Included

- executable source code
- README with architecture/setup/run instructions
- formal submission index:
  - `reports/submission/README.md`
- refreshed example reports generated from current pipeline:
  - `reports/finance_report.md`
  - `reports/healthcare_report.md`
- design notebooks for EDA/retrieval/Q&A aligned to assignment scope
- explicit design docs and evaluation summary:
  - `reports/design_retrieval_and_agents.md`
  - `reports/design_evaluation_framework.md`
  - `reports/final_evaluation_summary.md`

## Later Improvements (Conclusions)

Based on comparison against the private local reference report, the current RAG output is directionally aligned but not yet equivalent in coverage/depth.

Key conclusions:
- The sample PDF exposes only a small number of machine-joinable IDs (`postId`), so strict ID-overlap is a weak metric by itself.
- Similarity should be judged by a combination of signals: timeframe overlap, actor/theme overlap, structure compliance, and reference quality.
- Current RAG reports match core themes (ransomware/data breach) but are narrower than the sample report in incident breadth.

Planned improvements:
1. Increase retrieval breadth for report generation (`candidate_pool_size`, `top_k`) and enforce minimum incident count.
2. Add category-balanced retrieval (ransomware/data breach/vulnerability-exploit buckets).
3. Add explicit timeframe statement in report body with strict date-bound filtering when needed.
4. Improve reranking for report-style relevance (not only lexical overlap).
5. Build a small labeled benchmark set from sample-style incidents for stable retrieval evaluation.

Reference artifacts:
- `reports/report_comparison.md`
- `notebooks/05_report_alignment_poc.ipynb`
