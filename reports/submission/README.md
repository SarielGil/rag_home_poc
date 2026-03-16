# Submission Package

This folder is the formal submission index for the repository.

## Primary Artifacts

- `../../README.md`: project overview, setup, run commands, and repository layout
- `../finance_report.md`: generated finance sector report sample
- `../healthcare_report.md`: generated healthcare sector report sample
- `../final_evaluation_summary.md`: concise evaluation summary
- `../report_comparison.md`: comparison against the assignment sample report
- `../design_retrieval_and_agents.md`: retrieval and agent design notes
- `../design_evaluation_framework.md`: evaluation design and validation criteria

## Supporting Data

- `../../data/cleaned_data.csv`: cleaned dataset used by the app and local retrieval
- `../../data/cleaning_report.csv`: cleaning summary for the current cleaned dataset
- private raw dataset should be placed locally at `../../data/raw_input.csv`

## Assignment Sources

- private reference report should be placed locally at `../../assignments/reference_report.pdf`
- private assignment prompt should be placed locally at `../../assignments/assignment_prompt.docx`

## Reproduce

Clean the dataset:

```bash
python -m src.data_pipeline --input "data/raw_input.csv" --output "data/cleaned_data.csv" --report "data/cleaning_report.csv" --quarter last
```

Run the app:

```bash
streamlit run app.py
```

Regenerate sample reports:

```bash
GEMINI_API_KEY=... python3 generate_samples.py
```

Run targeted verification:

```bash
uv run pytest tests/test_rag.py tests/test_retrieval_web_recency.py
```
