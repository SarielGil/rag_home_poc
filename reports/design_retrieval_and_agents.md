# Design Document: Retrieval, Ranking, and Agent Architecture

## Goal
Design a robust report-generation system for sectoral cyber-threat reporting using the provided CTI dataset, with extensibility for open-topic requests.

## Current Retrieval Design
The implementation uses a RAG pipeline with:
- Sparse retrieval: BM25 over `Summary`
- Dense retrieval: Cohere embeddings (`embed-multilingual-v3.0`) + local Qdrant
- Hybrid retrieval: BM25 + dense with reciprocal rank fusion (RRF)
- Source toggle: local dataset or Brave web search
- Post-retrieval processing: dedupe + lightweight rerank

### Current Reranker Details
The current reranker is intentionally simple and deterministic:
- Local data score = `0.8 * token_overlap(query, Summary) + 0.2 * recency(Date)`
- Web data score = `token_overlap(query, title + summary)`

Process order:
1. Retrieve candidate pool (`candidate_pool_size`)
2. Dedupe candidates
3. Sort by rerank score
4. Keep top `top_k`

This improves freshness/relevance with low latency, but is weaker than a learned reranker.

### Why Hybrid as Default
Hybrid is the best general default because:
1. BM25 contributes precision on exact cyber/security terms.
2. Dense retrieval contributes semantic recall for paraphrases.
3. RRF reduces single-method failure modes.

## Open-Topic Retrieval Extension
For arbitrary open-topic prompts (not only NAICS sector prompts):
1. Query rewrite: expand entities/synonyms before retrieval.
2. Multi-query retrieval: run several focused subqueries.
3. Hybrid retrieval + reranking: improve relevance consistency.
4. Category balancing: enforce diversity across incident types.
5. Grounding constraints: all report claims must map to retrieved evidence.

## Retrieval Redesign for Arbitrary Open Text
If the input becomes a free-form topic rather than a NAICS sector, I would split retrieval into four explicit stages:

1. Topic interpretation:
- detect entity types in the user prompt: sector, company, malware family, country, actor, CVE, product, campaign
- extract time constraints and freshness intent
- classify whether the prompt is narrow ("Qilin attacks on hospitals in France") or broad ("financial fraud in LATAM")

2. Query decomposition:
- generate 3-8 focused retrieval queries rather than one generic query
- examples: base topic query, actor-focused query, victim-focused query, geo-focused query, attack-type query, timeframe-constrained query
- retain the original user wording as one of the queries to avoid over-normalizing intent

3. Multi-index retrieval:
- lexical retrieval over the local CTI dataset for exact matches
- dense retrieval over chunked CTI summaries for semantic recall
- optional graph/entity retrieval over extracted entities if the corpus is preprocessed into actor-victim-campaign relations
- optional web retrieval for freshness or missing coverage

4. Evidence fusion and reranking:
- deduplicate near-identical records
- score candidates on topicality, temporal fit, source quality, novelty, and claim utility
- enforce diversity so the final context is not dominated by one actor or one duplicated news cascade

## Proposed Retrieval Stack
For an open-topic RAG system, I would keep the current BM25+dense base but make the retrieval layer more structured:

- Index 1: document-level BM25 over cleaned summaries and extracted metadata
- Index 2: chunk-level dense vectors over summary paragraphs and inline fields
- Index 3: entity index keyed by victims, actors, malware names, products, countries, and industries
- Index 4: optional recency index for web/news items with publish-date normalization

The final candidate set would be built with reciprocal rank fusion followed by a learned reranker or API reranker.

## Ranking Signals
The reranker for open-topic retrieval should explicitly score:
- semantic relevance to the full user topic
- entity overlap: exact actor/victim/CVE/product matches
- temporal alignment: does the item fall inside the requested time window
- grounding richness: does the item contain concrete facts such as victim, date, actor, impact
- novelty/diversity: does it add a new incident rather than restate an existing one
- source confidence: dataset source quality, consistency across corroborating items, and web domain trust for external sources

## Key RAG Tradeoffs
- Recall vs precision: multi-query retrieval improves coverage, but without strong reranking it increases drift.
- Freshness vs reproducibility: web augmentation makes reports more current, but local-only retrieval is easier to reproduce exactly.
- Long context vs focused context: broad context helps coverage, but report quality degrades when the writer sees too many loosely related items.
- Structured preprocessing vs implementation cost: entity extraction and graph retrieval improve controllability, but they add an offline pipeline and error surface.
- Aggressive deduplication vs loss of corroboration: collapsing duplicates reduces noise, but the system still needs to preserve cross-source confirmation signals.

## Tradeoffs
- Accuracy vs latency: larger candidate pools improve coverage but increase runtime.
- Freshness vs stability: web results add recency but may reduce reproducibility.
- Breadth vs precision: broad retrieval increases incident diversity but may introduce noise.

## External Tools to Equip the System With
To go beyond the provided dataset for open-topic reports, I would equip the system with narrow, auditable tools rather than a generic browser-only approach:

- web/news search:
  - purpose: fill freshness gaps, find corroborating coverage, and capture breaking incidents absent from the internal dataset
  - examples: Brave News Search, Google Custom Search, GDELT-style news feeds
- vulnerability and exploit intelligence:
  - purpose: map open topics involving products/CVEs to authoritative vulnerability context
  - examples: NVD API, CISA KEV, Exploit-DB metadata, vendor advisories
- internet exposure / infrastructure enrichment:
  - purpose: add context for exposed services, vulnerable products, or attack surface discussions
  - examples: Shodan, Censys
- malware / campaign / IOC enrichment:
  - purpose: connect actor names, malware aliases, IOC clusters, and known TTPs
  - examples: VirusTotal, MISP/TAXII feeds, AbuseIPDB, AlienVault OTX
- entity enrichment:
  - purpose: normalize organizations, domains, countries, and industries
  - examples: WHOIS, RDAP, Clearbit-like company metadata, NAICS mapping tables
- translation:
  - purpose: improve recall for multilingual CTI and local-language forum content
  - examples: model translation tool or dedicated translation API

The key design principle is that each tool should contribute a specific evidence type that can be cited, not just more prose.

## Agent Architecture (Recommended Extension, Not Required for MVP)
Current system is intentionally non-agentic (single orchestrated RAG flow). For future scale, a multi-agent design can be added:
- Planner Agent: decomposes user objective into sub-queries.
- Retriever Agent: executes local/web retrieval and reranking.
- Critic Agent: checks grounding/completeness and requests additional retrieval.
- Writer Agent: composes the final report from approved context.

## Autonomous Agent Architecture
For the open-topic version, I would use a constrained multi-agent pipeline with typed handoffs rather than free-form autonomous loops:

1. Planner Agent
- input: user topic and report requirements
- output: query plan, time window, required evidence types, and unresolved questions
- responsibility: decide whether the topic needs external web/vuln/tool augmentation

2. Retrieval Agent
- input: query plan
- output: normalized evidence candidates with source metadata
- responsibility: run local hybrid retrieval first, then selectively call external tools for uncovered subtopics

3. Entity Resolution Agent
- input: retrieved evidence
- output: normalized actors, victims, locations, malware names, and aliases
- responsibility: merge synonyms such as "Qilin" vs alternate spellings, normalize victims, and collapse duplicate incidents

4. Verification Agent
- input: normalized evidence clusters
- output: approved claims and rejected claims with reasons
- responsibility: require every candidate claim to have one or more supporting evidence items, flag time-window violations, and request more retrieval if coverage is thin

5. Writer Agent
- input: approved claims and evidence citations
- output: draft report
- responsibility: write a coherent report without introducing unsupported claims

6. Judge/Critic Agent
- input: draft report plus evidence
- output: structured feedback on grounding, coverage, duplication, and coherence
- responsibility: either approve the report or send it back for another retrieval or writing pass

## Agent Collaboration Rules
- The planner cannot write the final report.
- The writer can only consume claims that passed verification.
- The critic cannot add new facts; it can only request retrieval or remove unsupported content.
- Every section in the final report must be backed by explicit evidence IDs.
- Agent loops should be capped to prevent latency explosions and unstable behavior.

## Why This Architecture
This architecture keeps the upside of agentic decomposition without turning the system into an opaque autonomous loop. It is easier to debug because each agent has a narrow contract, and it is easier to evaluate because failures can be attributed to planning, retrieval, verification, or writing separately.

### Why Not Full Agentic by Default
For assignment scope, full agentic flow is overkill:
- more complexity and latency
- harder reproducibility
- harder evaluation/debugging

Single-pipeline RAG is sufficient and easier to validate.

## Known Gaps
1. No explicit per-item NAICS classifier; sector relevance is query-driven.
2. Sample-report similarity depends on retrieval breadth and prompt tuning.
3. Sparse machine-joinable IDs in sample PDF limit strict overlap evaluation.

## Planned Improvements
1. Add sector classification layer (optional pre-filter).
2. Add stronger reranker (cross-encoder/rerank API).
3. Add category-aware retrieval quotas.
4. Add explicit evidence-to-claim validation pass.
