import pandas as pd

from src.data_pipeline import clean_data_with_report


def test_clean_data_with_report(tmp_path):
    df = pd.DataFrame(
        {
            "Id": ["1", "2", "2", "3", "4", "5"],
            "Summary": [
                "Finance breach in payment processor",
                "Healthcare ransomware at hospital",
                "Healthcare ransomware at hospital",  # duplicate by id
                None,
                "Very similar line one",
                "Very similar line one with tiny change",
            ],
            "Date": ["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04", "bad_date", "2024-01-05"],
            "Source": ["s1", "s2", "s2", "s3", "s4", "s4"],
            "Locations": ["US", "UK", "UK", "DE", None, "US"],
        }
    )

    inp = tmp_path / "raw.csv"
    out = tmp_path / "clean.csv"
    rep = tmp_path / "report.csv"
    df.to_csv(inp, index=False)

    cleaned, report = clean_data_with_report(str(inp), str(out), str(rep), quarter="all")

    assert out.exists()
    assert rep.exists()
    assert len(cleaned) == 4
    assert report.duplicate_ids_removed == 1
    assert report.rows_missing_summary == 1
    assert report.target_quarter == "all"
    assert "Unknown" in cleaned["Locations"].values
    assert "Quarter" in cleaned.columns


def test_default_text_dedup_keeps_latest_date(tmp_path):
    df = pd.DataFrame(
        {
            "Id": ["10", "11", "12"],
            "Summary": [
                "Same summary text",
                "Same summary text",
                "Unique summary",
            ],
            "Date": ["2024-01-01", "2024-01-03", "2024-01-02"],
            "Source": ["s1", "s2", "s3"],
            "Locations": ["US", "UK", "DE"],
        }
    )

    inp = tmp_path / "raw.csv"
    df.to_csv(inp, index=False)

    cleaned, report = clean_data_with_report(str(inp), quarter="all")

    # Default behavior should drop normalized-summary duplicates and keep latest date row.
    assert len(cleaned) == 2
    assert report.text_duplicates_removed == 1
    kept_ids = set(cleaned["Id"].astype(str).tolist())
    assert "11" in kept_ids
    assert "10" not in kept_ids


def test_cleaning_strips_emojis_from_stored_text(tmp_path):
    df = pd.DataFrame(
        {
            "Id": ["1"],
            "Summary": ["Bank hit 🔥 ransomware 🚨"],
            "Date": ["2024-01-01"],
            "Source": ["site😀"],
            "Locations": ["US 🇺🇸"],
        }
    )

    inp = tmp_path / "raw.csv"
    df.to_csv(inp, index=False)

    cleaned, _ = clean_data_with_report(str(inp), quarter="all")
    row = cleaned.iloc[0]
    assert "🔥" not in row["Summary"]
    assert "🚨" not in row["Summary"]
    assert "😀" not in row["Source"]
    assert "🇺🇸" not in row["Locations"]
