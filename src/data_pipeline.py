from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Dict, Optional

import pandas as pd


REQUIRED_COLUMNS = ["Id", "Summary", "Date", "Source", "Locations"]
EMOJI_RE = re.compile(
    "["
    "\U0001F1E6-\U0001F1FF"
    "\U0001F300-\U0001F5FF"
    "\U0001F600-\U0001F64F"
    "\U0001F680-\U0001F6FF"
    "\U0001F700-\U0001F77F"
    "\U0001F780-\U0001F7FF"
    "\U0001F800-\U0001F8FF"
    "\U0001F900-\U0001F9FF"
    "\U0001FA00-\U0001FA6F"
    "\U0001FA70-\U0001FAFF"
    "\u2600-\u26FF"
    "\u2700-\u27BF"
    "\u200D"
    "\uFE0F"
    "]+",
    flags=re.UNICODE,
)


@dataclass
class CleaningReport:
    total_rows_in: int
    total_rows_out: int
    full_duplicates_removed: int
    duplicate_ids_removed: int
    text_duplicates_removed: int
    rows_missing_summary: int
    rows_missing_locations: int
    rows_invalid_date: int
    target_quarter: str

    def to_dict(self) -> Dict[str, object]:
        return {
            "total_rows_in": self.total_rows_in,
            "total_rows_out": self.total_rows_out,
            "full_duplicates_removed": self.full_duplicates_removed,
            "duplicate_ids_removed": self.duplicate_ids_removed,
            "text_duplicates_removed": self.text_duplicates_removed,
            "rows_missing_summary": self.rows_missing_summary,
            "rows_missing_locations": self.rows_missing_locations,
            "rows_invalid_date": self.rows_invalid_date,
            "target_quarter": self.target_quarter,
        }


def _validate_columns(df: pd.DataFrame) -> None:
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"Missing required columns: {missing}")


def normalize_text(s: str) -> str:
    return " ".join(strip_emojis(str(s)).lower().split())


def strip_emojis(text: str) -> str:
    return EMOJI_RE.sub("", str(text))


def detect_text_duplicates(df: pd.DataFrame) -> pd.DataFrame:
    """Find exact duplicates by normalized summary text."""
    x = df.copy()
    x["summary_norm"] = x["Summary"].astype(str).map(normalize_text)
    dupes = x[x.duplicated(subset=["summary_norm"], keep=False)].copy()
    if dupes.empty:
        return pd.DataFrame(columns=["Id", "Date", "summary_norm"])
    return dupes[["Id", "Date", "summary_norm"]].sort_values(["summary_norm", "Date"], ascending=[True, False])


def clean_data(input_path: str, output_path: Optional[str] = None) -> pd.DataFrame:
    cleaned, _ = clean_data_with_report(input_path=input_path, output_path=output_path)
    return cleaned


def clean_data_with_report(
    input_path: str,
    output_path: Optional[str] = None,
    report_path: Optional[str] = None,
    drop_text_duplicates: bool = True,
    quarter: str = "last",
) -> tuple[pd.DataFrame, CleaningReport]:
    df = pd.read_csv(input_path)
    _validate_columns(df)

    total_rows_in = len(df)

    df = df.copy()
    # Remove emojis before profiling and dedup to keep stored DB text clean.
    for col in ["Summary", "Source", "Locations"]:
        df[col] = df[col].apply(lambda x: strip_emojis(x) if pd.notna(x) else x)

    rows_missing_summary = int((df["Summary"].isna() | (df["Summary"].astype(str).str.strip() == "")).sum())
    rows_missing_locations = int(df["Locations"].isna().sum())

    df["Date"] = pd.to_datetime(df["Date"], errors="coerce")
    rows_invalid_date = int(df["Date"].isna().sum())

    full_dupes_before = int(df.duplicated().sum())
    df = df.drop_duplicates()

    dup_ids_before = int(df.duplicated(subset=["Id"]).sum())
    df = df.sort_values(by=["Date"], ascending=False, na_position="last")
    df = df.drop_duplicates(subset=["Id"], keep="first")

    df = df[~(df["Summary"].isna() | (df["Summary"].astype(str).str.strip() == ""))]

    # Quarter selection: "last" (default), "all", or explicit value like "2025Q4".
    valid_quarters = df["Date"].dropna().dt.to_period("Q")
    if quarter == "all":
        target_quarter = "all"
    elif quarter == "last":
        if valid_quarters.empty:
            target_quarter = "none"
            df = df.iloc[0:0]
        else:
            target_quarter = str(valid_quarters.max())
            df = df[df["Date"].dt.to_period("Q").astype(str) == target_quarter]
    else:
        target_quarter = quarter
        df = df[df["Date"].dt.to_period("Q").astype(str) == target_quarter]

    text_dup_count_before = int(
        df.assign(summary_norm=df["Summary"].astype(str).map(normalize_text)).duplicated(subset=["summary_norm"]).sum()
    )
    if drop_text_duplicates:
        df = (
            df.assign(summary_norm=df["Summary"].astype(str).map(normalize_text))
            .drop_duplicates(subset=["summary_norm"], keep="first")
            .drop(columns=["summary_norm"])
        )

    df["Locations"] = df["Locations"].fillna("Unknown").astype(str).str.strip()
    df["Quarter"] = df["Date"].dt.to_period("Q").astype(str)
    df = df.sort_values(by=["Date", "Id"], ascending=[False, True], na_position="last").reset_index(drop=True)

    report = CleaningReport(
        total_rows_in=total_rows_in,
        total_rows_out=len(df),
        full_duplicates_removed=full_dupes_before,
        duplicate_ids_removed=dup_ids_before,
        text_duplicates_removed=text_dup_count_before if drop_text_duplicates else 0,
        rows_missing_summary=rows_missing_summary,
        rows_missing_locations=rows_missing_locations,
        rows_invalid_date=rows_invalid_date,
        target_quarter=target_quarter,
    )

    if output_path:
        df.to_csv(output_path, index=False)
    if report_path:
        pd.DataFrame([report.to_dict()]).to_csv(report_path, index=False)

    return df, report


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Clean raw threat intelligence data")
    parser.add_argument("--input", type=str, required=True, help="Path to raw CSV file")
    parser.add_argument("--output", type=str, required=True, help="Path to save cleaned CSV file")
    parser.add_argument("--report", type=str, default=None, help="Optional path to save cleaning report CSV")
    parser.add_argument(
        "--drop-text-duplicates",
        dest="drop_text_duplicates",
        action="store_true",
        help="Remove duplicates by normalized Summary text after ID-based dedup (keeps latest Date). Default: enabled.",
    )
    parser.add_argument(
        "--keep-text-duplicates",
        dest="drop_text_duplicates",
        action="store_false",
        help="Disable normalized Summary deduplication.",
    )
    parser.set_defaults(drop_text_duplicates=True)
    parser.add_argument(
        "--quarter",
        type=str,
        default="last",
        help='Quarter to keep: "last", "all", or explicit value like "2025Q4".',
    )
    args = parser.parse_args()

    cleaned_df, cleaning_report = clean_data_with_report(
        args.input,
        args.output,
        args.report,
        drop_text_duplicates=args.drop_text_duplicates,
        quarter=args.quarter,
    )
    print(f"Cleaned data saved to {args.output}. Shape: {cleaned_df.shape}")
    print(f"Cleaning report: {cleaning_report.to_dict()}")
