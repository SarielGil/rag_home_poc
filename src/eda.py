from __future__ import annotations

from typing import Any, Dict

import pandas as pd

from src.data_pipeline import detect_text_duplicates


def build_eda_summary(df: pd.DataFrame, quarter: str = "all") -> Dict[str, Any]:
    required = ["Id", "Summary", "Date", "Source", "Locations"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"Missing columns for EDA: {missing}")

    x = df.copy()
    x["Date"] = pd.to_datetime(x["Date"], errors="coerce")
    x["Quarter"] = x["Date"].dt.to_period("Q").astype(str)

    available_quarters = sorted(x["Quarter"].dropna().unique().tolist())
    if quarter == "all":
        selected_quarter = "all"
    elif quarter == "last":
        selected_quarter = max(available_quarters) if available_quarters else "none"
        x = x[x["Quarter"] == selected_quarter]
    else:
        selected_quarter = quarter
        x = x[x["Quarter"] == selected_quarter]

    summary = {
        "selected_quarter": selected_quarter,
        "available_quarters": available_quarters,
        "rows": len(x),
        "unique_ids": int(x["Id"].nunique(dropna=False)),
        "full_duplicate_rows": int(x.duplicated().sum()),
        "duplicate_ids": int(x.duplicated(subset=["Id"]).sum()),
        "missing": x.isna().sum().to_dict(),
        "date_min": x["Date"].min(),
        "date_max": x["Date"].max(),
        "top_sources": x["Source"].value_counts().head(10),
        "rare_sources": x["Source"].value_counts().tail(10),
    }

    loc = x["Locations"].fillna("").astype(str)
    exploded = (
        loc.str.split(",").explode().str.strip().replace("", pd.NA).dropna().value_counts().head(15)
    )
    summary["top_locations"] = exploded

    # Duplicate treatment profile
    after_full = x.drop_duplicates()
    after_id = after_full.sort_values("Date", ascending=False, na_position="last").drop_duplicates(
        subset=["Id"], keep="first"
    )
    summary["duplicate_treatment"] = {
        "rows_in_scope": len(x),
        "after_full_dedup": len(after_full),
        "after_id_latest_dedup": len(after_id),
        "full_duplicates_removed": int(len(x) - len(after_full)),
        "id_duplicates_removed_after_full": int(len(after_full) - len(after_id)),
    }

    summary["text_duplicate_candidates"] = detect_text_duplicates(x)
    return summary
