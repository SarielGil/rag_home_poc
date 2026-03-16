from src.generator import ReportGenerator


def test_local_references_are_title_based():
    gen = ReportGenerator()
    docs = [
        {
            "Id": "1",
            "Date": "2025-10-23",
            "Source": "site7",
            "Locations": "Oman",
            "Summary": (
                "The KillSecurity group has listed a ransomware attack on a platform named Ithbar.\n\n"
                "Victim Name: Ithbar\n"
                "Group: KillSecurity\n"
                "Sector: Finance"
            ),
        }
    ]

    refs = gen._build_references_block(docs, is_web=False)

    assert refs == "1. Ithbar Ransomware Incident"


def test_ensure_report_structure_normalizes_reference_labels_and_section():
    gen = ReportGenerator()
    docs = [
        {
            "Id": "1",
            "Date": "2025-10-23",
            "Source": "site7",
            "Locations": "Oman",
            "Summary": (
                "The KillSecurity group has listed a ransomware attack on a platform named Ithbar.\n\n"
                "Victim Name: Ithbar\n"
                "Group: KillSecurity\n"
                "Sector: Finance"
            ),
        }
    ]
    raw = """# Preface

# Title: Finance Sector Threat Report
- report_date: 2026-03-16
- sector: Finance
- timeframe: previous quarter

## Executive Summary
Summary.

## Incident Breakdown
### Ransomware
- Incident: Ithbar attack
- Date: 2025-10-23
- Affected Organization: Ithbar
- Attacking Group: KillSecurity
- Attack Type: ransomware
- Summary: Summary.
- Reference: [1] 12345

## Key Takeaways
- One.

## References
1. ID: 12345
"""

    normalized = gen._ensure_report_structure(raw, sector="Finance", context_docs=docs, is_web=False)

    assert normalized.startswith("# Title: Finance Sector Threat Report")
    assert "- Reference: [1] Ithbar Ransomware Incident" in normalized
    assert "\n## References\n1. Ithbar Ransomware Incident" in normalized
