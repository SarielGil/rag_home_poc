# Design Document: Evaluation Framework

## Objectives
Evaluate reliability and quality of:
1. data cleaning pipeline
2. retrieval component
3. generated report output

The evaluation design should measure both component correctness and end-to-end analyst usefulness. For this assignment, I would evaluate the system at three levels: offline component benchmarks, structured human/LLM judgment, and end-to-end report acceptance checks.

## 1) Data Pipeline Evaluation
Checks:
- full duplicate removal
- duplicate ID handling (keep latest by date)
- missing-value handling
- quarter filtering correctness (`--quarter last`)

Primary metrics:
- rows removed by rule
- invalid date count
- missing location count
- final quarter consistency (`Quarter` unique count)

Additional validation:
- schema validation on every run
- spot checks that deduplication does not merge distinct incidents with similar summaries
- temporal validation that all retained records fall inside the intended quarter range
- regression tests on known dirty examples: missing dates, malformed locations, duplicate IDs, and near-duplicate summaries

Main risk:
- aggressive text deduplication can remove legitimate follow-up posts about the same victim or actor

Mitigation:
- keep a held-out sample of near-duplicates for manual review
- measure how often dropped rows contain unique victims, dates, or sources

## 2) Retrieval Evaluation
Use two layers:

### A. Fast Proxy Metrics
- Precision@k
- MRR-like first relevant rank
- overlap with known sample-linked IDs (when available)
- Recall@k on a manually judged benchmark set
- nDCG@k when graded relevance labels are available
- diversity score: unique incidents, actors, and attack types in top-k
- time-window precision: fraction of retrieved items inside the requested quarter or topic window

### B. Judged Quality
- LLM-as-judge scorecard (blind A/B/C method labels)
- dimensions: sector relevance, time relevance, coverage, non-redundancy, grounding utility, overall

Benchmark construction:
- build a small labeled query set covering at least:
  - clear sector prompts
  - ambiguous sector prompts
  - actor-centric prompts
  - geography-constrained prompts
  - broad open-topic prompts
- label each query with relevant/non-relevant documents and at least one "gold" report outline
- include adversarial queries that should return little or no context

Judging process:
- use human review on a representative subset
- use LLM-as-judge for scale, but calibrate it against human labels first
- track agreement between judge and human reviewers instead of trusting judge outputs blindly

Important caveat:
Sample PDF exposes very few machine-joinable `postId`s, so strict ID-overlap is insufficient alone.

## 3) Generation Evaluation
Validate:
- output structure presence (title/report_date/sector/timeframe/sections/references)
- grounding quality (claims traceable to retrieved context)
- incident-level formatting consistency

Suggested checks:
- schema/section validator
- sampled manual review for hallucination
- references count and traceability
- contradiction check: report must not claim facts absent from evidence
- omission check: important retrieved incidents should not be systematically ignored
- duplication check: the same incident should not appear multiple times under different wording
- coverage check: output should mention the dominant attack types/actors present in context when they are statistically significant

Recommended generation metrics:
- schema pass rate
- citation coverage: percentage of paragraphs or incident bullets with traceable references
- claim grounding rate: percentage of sampled claims supported by evidence
- hallucination rate: unsupported claims per report
- compression quality: how many relevant incidents are represented without bloating the report
- consistency across runs at low temperature

## 4) Risks and Mitigations
- API rate limits (Cohere/Gemini):
  - mitigation: retry/backoff, fallback to BM25, cache
- stale/biased retrieval:
  - mitigation: source toggles and explicit date controls
- overfitting to lexical terms:
  - mitigation: hybrid retrieval + judged evaluation
- narrow context coverage:
  - mitigation: increase candidate pool, category balancing

Additional risks:
- judge bias: LLM evaluators may prefer polished writing over factual grounding
  - mitigation: score grounding separately and always include human spot checks
- evaluation leakage: prompts and scoring rubrics may overfit to the sample PDF
  - mitigation: evaluate on sectors and topics not represented in the sample report
- hidden retrieval failure: a fluent generator can mask poor retrieval quality
  - mitigation: evaluate retrieval independently before evaluating generation
- reproducibility drift from external web data
  - mitigation: snapshot URLs, dates, and normalized result payloads during evaluation

## 5) Acceptance Criteria (Practical)
Minimum:
1. Pipeline produces clean last-quarter dataset reproducibly.
2. Retrieval demonstrates stable relevance across sectors and query styles.
3. Generated report follows required structure with grounded references.
4. Two sample reports generated from current pipeline (Finance + one additional sector).

Suggested bar for a strong submission:
- all automated tests pass
- schema validator passes on 100% of sampled reports
- human-judged grounding score is high enough that unsupported claims are rare
- retrieval benchmark shows acceptable Precision@5 and Recall@10 across major sector queries
- no major regressions when switching from finance to a less represented sector

## 6) Current Status Snapshot
- automated tests passing
- end-to-end UI and notebooks operational
- report-style formatting improved
- remaining gap: broader incident/category coverage to better match sample report depth

## Validation Workflow I Would Use In Practice
1. Run data pipeline tests and inspect the cleaning report.
2. Run retrieval benchmarks on a labeled sector/open-topic query set.
3. Sample top-k results for manual inspection to verify time filtering and sector relevance.
4. Generate reports for multiple sectors and open topics.
5. Run a schema/grounding validator over those reports.
6. Perform targeted human review on failures, then attribute each failure to data cleaning, retrieval, reranking, prompting, or post-processing.

This workflow makes the evaluation actionable. Instead of only saying that the final report is weak, it identifies which pipeline component is responsible and what should be changed next.
