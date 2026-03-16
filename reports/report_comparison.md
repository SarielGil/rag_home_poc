# Report Comparison: Sample PDF vs Generated RAG

## Verdict
The current RAG report is structurally strong and close in style, but still narrower than the sample report in breadth and category diversity.

**Heuristic score:** **85.5/100**

## Side-by-Side Summary
| Dimension | Sample PDF (Financial Sectoral Report) | Generated RAG Report | Assessment |
|---|---|---|---|
| Structure and sections | Present | Present (with incident-level formatting) | Good |
| Time window statement | 2025-09-04 to 2025-12-04 | `timeframe: previous quarter` + dated incidents | Good |
| Breadth of incidents | High (multi-page incident list) | Medium (top-k constrained) | Gap |
| Theme coverage | Ransomware, Data Breach, Vulnerabilities/Exploits, Recommendations | Mainly Ransomware + Data Breach + Takeaways | Partial |
| Threat-actor overlap | clop, killsecurity, nova, qilin, warlock | akira, killsecurity, nova, qilin | Overlap: killsecurity, nova, qilin |
| Reference depth | Long list | 7 listed references | Lower depth |
| PDF linked postId overlap | N/A | 0 / 2 | Low overlap in this run |

## PRD Compliance Check
- Required fields/sections present: {'title': True, 'report_date': True, 'sector': True, 'timeframe': True, 'executive_summary': True, 'incident_breakdown': True, 'key_takeaways': True, 'references': True}
- Report grounded in retrieved context: **Yes**
- References included: **Yes**
- Previous-quarter intent: **Yes**

## What Improved
1. Incident-level formatting now matches sample style better (`Date`, `Affected Organization`, `Attacking Group`, `Attack Type`, `Summary`, `Reference`).
2. Timeframe field added explicitly.
3. Structured sections (`Executive Summary`, `Incident Breakdown`, `Key Takeaways`, `References`) are consistent.

## Remaining Gaps
1. Incident breadth is lower than sample report due to limited top-k context.
2. Coverage of vulnerability/exploit category remains weak.
3. Exact overlap with sample-linked IDs remains low (limited by sparse exposed `postId` links).

## Next Tuning Steps
1. Increase `candidate_pool_size` and `top_k` for final report runs.
2. Add category-balanced retrieval quotas.
3. Add reranking optimized for report-style relevance.
