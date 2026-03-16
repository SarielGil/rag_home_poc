from __future__ import annotations

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
REPORTS_DIR = PROJECT_ROOT / "reports"
NOTEBOOKS_DIR = PROJECT_ROOT / "notebooks"
ASSIGNMENTS_DIR = PROJECT_ROOT / "assignments"

RAW_DATA_PATH = first_existing_path(
    DATA_DIR / "raw_input.csv",
    DATA_DIR / "data (4).csv",
)
CLEANED_DATA_PATH = DATA_DIR / "cleaned_data.csv"
CLEANING_REPORT_PATH = DATA_DIR / "cleaning_report.csv"


def first_existing_path(*candidates: Path) -> Path:
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]
