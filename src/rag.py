from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
import logging
import re
from typing import List, Optional

import pandas as pd

from src.generator import ReportGenerator
from src.retrieval import RetrievalSystem

logger = logging.getLogger(__name__)


@dataclass
class RAGConfig:
    data_source: str = "local"  # local | web
    retrieval_method: str = "hybrid"  # bm25 | dense | hybrid
    top_k: int = 6
    candidate_pool_size: int = 18
    rerank: bool = True
    web_dedup_strategy: str = "keep_first"  # keep_first | merge_by_url
    web_freshness: str = "last_q"  # last_q | auto | pd | pw | pm | py | YYYY-MM-DDtoYYYY-MM-DD | ""
    question_rewrite: bool = True
    sector_hint: str = ""
    strict_relevance: bool = True
    min_overlap_local: float = 0.08
    min_overlap_web: float = 0.05
    min_query_token_hits: int = 1
    web_max_age_days: Optional[int] = 180  # Default 6 months for report context awareness
    web_result_filters: str = "web,news"   # Improve relevance


class RAGSystem:
    """End-to-end RAG flow for report generation and Q&A."""

    _STOPWORDS = {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "how",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "was",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "with",
    }

    def __init__(self, retriever: RetrievalSystem, generator: ReportGenerator):
        self.retriever = retriever
        self.generator = generator

    def retrieve(self, query: str, config: RAGConfig) -> List[dict]:
        pool_size = max(config.top_k, config.candidate_pool_size)
        docs = self._retrieve_once(query=query, config=config, pool_size=pool_size)

        docs = self._dedupe_docs(
            docs,
            is_web=(config.data_source == "web"),
            web_dedup_strategy=config.web_dedup_strategy,
        )

        # Multilingual fallback: if local retrieval is weak/empty, translate query and retry.
        should_retry_translation = (
            config.data_source == "local"
            and (not docs or len(docs) < max(2, config.top_k // 2))
            and self._looks_non_english(query)
        )
        if should_retry_translation:
            translated = self.generator.translate_to_english(query)
            if translated and translated.strip().lower() != query.strip().lower():
                retry_docs = self._retrieve_once(query=translated, config=config, pool_size=pool_size)
                retry_docs = self._dedupe_docs(
                    retry_docs,
                    is_web=False,
                    web_dedup_strategy=config.web_dedup_strategy,
                )
                if retry_docs:
                    docs = retry_docs

        if config.rerank:
            docs = self._rerank_docs(query, docs, is_web=(config.data_source == "web"))
        if config.strict_relevance:
            before = len(docs)
            docs = self._filter_relevant_docs(query=query, docs=docs, config=config, is_web=(config.data_source == "web"))
            logger.info(
                "Strict relevance filter: kept %s/%s docs for query=%r",
                len(docs),
                before,
                query,
                query,
            )
        
        if config.data_source == "web" and config.web_max_age_days is not None:
            before_age = len(docs)
            docs = self._filter_by_age(docs, max_days=config.web_max_age_days)
            logger.info(
                "Age filter (context awareness): kept %s/%s docs for query=%r (max_age=%s days)",
                len(docs),
                before_age,
                query,
                config.web_max_age_days,
            )

        return docs[: config.top_k]

    def _retrieve_once(self, query: str, config: RAGConfig, pool_size: int) -> List[dict]:
        if config.data_source == "web":
            freshness = self._resolve_web_freshness(query=query, configured=config.web_freshness)
            # Use getattr for flexibility or update search_web signature
            return self.retriever.search_web(
                query, 
                num_results=pool_size, 
                freshness=freshness,
                result_filters=config.web_result_filters
            )
        return self.retriever.search_local(query, top_k=pool_size, method=config.retrieval_method)

    @staticmethod
    def _resolve_web_freshness(query: str, configured: str) -> str:
        cfg = str(configured or "").strip().lower()
        if cfg in {"last_q", "last quarter", "last_quarter", "lq"}:
            return RAGSystem._last_completed_quarter_range()
        if cfg and cfg not in {"auto", "none"}:
            return configured
        if cfg == "none":
            return ""

        q = str(query).lower()
        if any(k in q for k in ["today", "last 24", "past 24", "24 hours"]):
            return "pd"
        if any(k in q for k in ["this week", "past week", "last week", "latest", "recent"]):
            return "pw"
        if any(k in q for k in ["this month", "past month", "last month"]):
            return "pm"
        if any(k in q for k in ["this year", "past year", "last year"]):
            return "py"
        # If no timeframe keywords found, do not restrict by date. 
        # This prevents accidental filtering of relevant but non-recent results in general Q&A.
        return ""

    @staticmethod
    def _last_completed_quarter_range(today: Optional[date] = None) -> str:
        current = today or date.today()
        quarter = ((current.month - 1) // 3) + 1
        if quarter == 1:
            lq_year, lq_quarter = current.year - 1, 4
        else:
            lq_year, lq_quarter = current.year, quarter - 1

        start_month = {1: 1, 2: 4, 3: 7, 4: 10}[lq_quarter]
        start = date(lq_year, start_month, 1)
        if lq_quarter == 4:
            end = date(lq_year, 12, 31)
        else:
            end = date(lq_year, start_month + 3, 1) - timedelta(days=1)
        return f"{start.isoformat()}to{end.isoformat()}"

    def generate_sector_report(self, sector: str, config: RAGConfig) -> dict:
        query = f"{sector} sector cyber threats in previous quarter"
        context_docs = self.retrieve(query=query, config=config)
        sector_evidence_found = True
        if config.data_source == "local":
            before = len(context_docs)
            focused = self._apply_sector_focus(context_docs, sector)
            if focused:
                context_docs = focused
            else:
                sector_evidence_found = False
            logger.info(
                "Sector focus filter: kept %s/%s docs for sector=%r",
                len(context_docs),
                before,
                sector,
            )
            before_inc = len(context_docs)
            incident_docs = self._apply_incident_focus(context_docs)
            if incident_docs:
                context_docs = incident_docs
            logger.info(
                "Incident focus filter: kept %s/%s docs for sector=%r",
                len(context_docs),
                before_inc,
                sector,
            )
        if not sector_evidence_found:
            logger.warning("No sector evidence found for sector=%r in retrieved docs.", sector)
            return {
                "report": self.generator.build_no_sector_evidence_report(
                    sector=sector,
                    context_docs=context_docs,
                    is_web=(config.data_source == "web"),
                ),
                "context_docs": context_docs,
            }
        if not context_docs:
            return {"report": "No context retrieved.", "context_docs": []}
        report = self.generator.generate_report(
            sector=sector,
            context_docs=context_docs,
            is_web=(config.data_source == "web"),
        )
        return {"report": report, "context_docs": context_docs}

    def answer_question(self, question: str, config: RAGConfig) -> dict:
        context_docs = self._retrieve_for_question(question=question, config=config)
        if not context_docs:
            return {"answer": "No relevant context found.", "context_docs": []}
        sector_constrained = self._should_apply_sector_hint(question=question, sector_hint=config.sector_hint)
        if config.data_source == "local" and config.sector_hint and sector_constrained:
            focused = self._apply_sector_focus(context_docs, config.sector_hint)
            if focused:
                context_docs = focused
            else:
                return {
                    "answer": (
                        f"No sector-specific evidence found in retrieved context for `{config.sector_hint}`.\n\n"
                        "<!-- sector_evidence_missing: retrieved context lacks sector fields/tokens for requested sector -->"
                    ),
                    "context_docs": context_docs,
                }
        answer = self.generator.answer_question(
            question=question,
            context_docs=context_docs,
            is_web=(config.data_source == "web"),
        )
        return {"answer": answer, "context_docs": context_docs}

    def _retrieve_for_question(self, question: str, config: RAGConfig) -> List[dict]:
        pool_size = max(config.top_k, config.candidate_pool_size)
        queries = [question]
        sector_constrained = self._should_apply_sector_hint(question=question, sector_hint=config.sector_hint)

        if config.sector_hint and sector_constrained:
            queries.append(f"{config.sector_hint} {question}")

        if config.question_rewrite:
            rewrite_sector_hint = config.sector_hint if sector_constrained else ""
            rewritten = self.generator.rewrite_retrieval_query(question=question, sector_hint=rewrite_sector_hint)
            if rewritten and rewritten.strip().lower() not in {q.strip().lower() for q in queries}:
                queries.append(rewritten)

        docs = []
        for q in queries:
            docs.extend(self._retrieve_once(query=q, config=config, pool_size=pool_size))

        docs = self._dedupe_docs(
            docs,
            is_web=(config.data_source == "web"),
            web_dedup_strategy=config.web_dedup_strategy,
        )

        should_retry_translation = (
            config.data_source == "local"
            and (not docs or len(docs) < max(2, config.top_k // 2))
            and self._looks_non_english(question)
        )
        if should_retry_translation:
            translated = self.generator.translate_to_english(question)
            if translated and translated.strip().lower() not in {q.strip().lower() for q in queries}:
                docs.extend(self._retrieve_once(query=translated, config=config, pool_size=pool_size))
                docs = self._dedupe_docs(
                    docs,
                    is_web=False,
                    web_dedup_strategy=config.web_dedup_strategy,
                )

        if config.rerank:
            docs = self._rerank_docs(question, docs, is_web=(config.data_source == "web"))
        if config.strict_relevance:
            before = len(docs)
            docs = self._filter_relevant_docs(
                query=question,
                docs=docs,
                config=config,
                is_web=(config.data_source == "web"),
            )
            logger.info(
                "Strict relevance filter (Q&A): kept %s/%s docs for question=%r",
                len(docs),
                before,
                question,
            )

        return docs[: config.top_k]

    def _should_apply_sector_hint(self, question: str, sector_hint: str) -> bool:
        if not sector_hint:
            return False
        q_tokens = self._tokenize(question)
        if not q_tokens:
            return False
        s_tokens = self._tokenize(sector_hint)
        if q_tokens & s_tokens:
            return True
        q = str(question).lower()
        return "this sector" in q or "selected sector" in q

    @staticmethod
    def _dedupe_docs(docs: List[dict], is_web: bool, web_dedup_strategy: str = "keep_first") -> List[dict]:
        if is_web and web_dedup_strategy == "merge_by_url":
            return RAGSystem._merge_web_docs_by_url(docs)

        seen = set()
        out = []
        for d in docs:
            if is_web:
                key = (str(d.get("url", "")), str(d.get("title", "")))
            else:
                key = (
                    str(d.get("Id", "")),
                    " ".join(str(d.get("Summary", "")).lower().split())[:280],
                )
            if key in seen:
                continue
            seen.add(key)
            out.append(d)
        return out

    @staticmethod
    def _merge_web_docs_by_url(docs: List[dict]) -> List[dict]:
        merged = {}
        for d in docs:
            url = str(d.get("url", "")).strip()
            title = str(d.get("title", "")).strip()
            summary = str(d.get("summary", "")).strip()
            key = url if url else f"title::{title.lower()}"

            if key not in merged:
                merged[key] = {
                    "title": title,
                    "summary": summary,
                    "url": url,
                    "source": d.get("source", "Brave Web Search"),
                    "merged_items": 1,
                }
                continue

            item = merged[key]
            item["merged_items"] = int(item.get("merged_items", 1)) + 1

            if title and title != item.get("title"):
                existing = item.get("alternate_titles", [])
                if title not in existing:
                    existing.append(title)
                item["alternate_titles"] = existing

            existing_summary = str(item.get("summary", ""))
            if summary and summary not in existing_summary:
                item["summary"] = (existing_summary + "\n- " + summary).strip()

        return list(merged.values())

    @staticmethod
    def _normalize_token(token: str) -> str:
        token = token.lower().strip()
        if len(token) <= 3:
            return token
        for suffix in ("ing", "ed", "es", "s"):
            if token.endswith(suffix) and len(token) > len(suffix) + 2:
                return token[: -len(suffix)]
        return token

    @classmethod
    def _tokenize(cls, text: str) -> set[str]:
        raw = re.findall(r"[a-zA-Z0-9]+", str(text).lower())
        out = set()
        for token in raw:
            if token in cls._STOPWORDS or len(token) < 3:
                continue
            out.add(cls._normalize_token(token))
        return out

    @classmethod
    def _token_overlap_details(cls, query: str, text: str) -> tuple[float, int]:
        q = cls._tokenize(query)
        t = cls._tokenize(text)
        if not q:
            return 0.0, 0
        hits = len(q & t)
        return hits / len(q), hits

    @classmethod
    def _token_overlap(cls, query: str, text: str) -> float:
        overlap, _ = cls._token_overlap_details(query, text)
        return overlap

    @staticmethod
    def _extract_inline_fields(summary: str) -> dict:
        out = {}
        for k, v in re.findall(r"(?im)^\s*([A-Za-z][A-Za-z ]{2,40}):\s*(.+?)\s*$", str(summary)):
            key = " ".join(k.lower().split())
            if key in {"victim name", "victim domain", "sector", "industry", "location", "threat actor", "group"}:
                out[key] = v.strip()
        return out

    def _doc_search_text(self, doc: dict) -> str:
        summary = str(doc.get("Summary", ""))
        source = str(doc.get("Source", ""))
        locations = str(doc.get("Locations", ""))
        inline = self._extract_inline_fields(summary)
        parts = [summary, f"Source: {source}", f"Locations: {locations}"]
        if "sector" in inline:
            parts.append(f"Sector: {inline['sector']}")
        if "industry" in inline:
            parts.append(f"Industry: {inline['industry']}")
        if "victim name" in inline:
            parts.append(f"Victim: {inline['victim name']}")
        return "\n".join(p for p in parts if p and p.strip())

    @staticmethod
    def _looks_non_english(text: str) -> bool:
        # Lightweight heuristic: if query includes non-ASCII chars, treat as multilingual.
        return any(ord(ch) > 127 for ch in str(text))

    def _filter_relevant_docs(self, query: str, docs: List[dict], config: RAGConfig, is_web: bool) -> List[dict]:
        if not docs:
            return docs
        if not self._tokenize(query):
            # Non-ASCII or low-signal query text: keep retrieved docs to avoid false empty results.
            return docs

        min_overlap = config.min_overlap_web if is_web else config.min_overlap_local
        filtered = []
        for doc in docs:
            if is_web:
                text = f"{doc.get('title', '')} {doc.get('summary', '')}"
            else:
                text = self._doc_search_text(doc)
            overlap, token_hits = self._token_overlap_details(query, text)
            if overlap >= min_overlap and token_hits >= config.min_query_token_hits:
                filtered.append(doc)
        return filtered

    def _apply_sector_focus(self, docs: List[dict], sector: str) -> List[dict]:
        if not docs:
            return docs
        sector_tokens = self._tokenize(sector)
        if not sector_tokens:
            return docs
        keep = []
        for doc in docs:
            d_tokens = self._tokenize(self._doc_search_text(doc))
            if sector_tokens & d_tokens:
                keep.append(doc)
        return keep

    @staticmethod
    def _is_incident_like_doc(summary: str) -> bool:
        s = str(summary).lower()
        strong_patterns = [
            r"\bvictim name\s*:",
            r"\bvictim domain\s*:",
            r"\bhas targeted\b",
            r"\bhas been targeted\b",
            r"\bwas targeted\b",
            r"\bwas attacked\b",
            r"\battacked by\b",
            r"\btargeted .*? in a ransomware attack\b",
            r"\bdata breach (?:involving|occurred|reported)\b",
        ]
        if any(re.search(p, s) for p in strong_patterns):
            return True

        # Exclude aggregate/trend writeups unless strong incident markers exist.
        trend_markers = [
            "incidents reported",
            "report highlights",
            "research attributes",
            "researchers stress",
            "the report also notes",
            "recommending",
            "high-risk sectors",
            "supply chain attacks",
        ]
        trend_score = sum(1 for m in trend_markers if m in s)
        if trend_score >= 2:
            return False

        fallback_patterns = [
            r"\bransomware attack\b",
            r"\bdata breach\b",
            r"\battacked by\b",
            r"\bcompromis(?:ed|e)\b",
            r"\bleak(?:ed|age)\b",
        ]
        return any(re.search(p, s) for p in fallback_patterns)

    def _apply_incident_focus(self, docs: List[dict]) -> List[dict]:
        if not docs:
            return docs
        incident = [d for d in docs if self._is_incident_like_doc(d.get("Summary", ""))]
        return incident

    def _rerank_docs(self, query: str, docs: List[dict], is_web: bool) -> List[dict]:
        if not docs:
            return docs

        scored = []
        for doc in docs:
            if is_web:
                text = f"{doc.get('title', '')} {doc.get('summary', '')}"
                overlap = self._token_overlap(query, text)
                recency = self._recency_score(doc.get("published_date") or doc.get("date"))
                score = 0.85 * overlap + 0.15 * recency
            else:
                text = self._doc_search_text(doc)
                overlap = self._token_overlap(query, text)
                recency = self._recency_score(doc.get("Date"))
                # Lightweight rerank for relevance + freshness within last-quarter data.
                score = 0.8 * overlap + 0.2 * recency
            scored.append((score, doc))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [doc for _, doc in scored]

    @staticmethod
    def _recency_score(date_value) -> float:
        if date_value is None:
            return 0.0
        try:
            dt = pd.to_datetime(date_value, errors="coerce")
            if pd.isna(dt):
                return 0.0
            if hasattr(dt, "to_pydatetime"):
                dt = dt.to_pydatetime()
            now = datetime.utcnow()
            days = max((now - dt).days, 0)
            return 1.0 / (1.0 + days / 30.0)
        except Exception:
            return 0.0

    def _filter_by_age(self, docs: List[dict], max_days: int) -> List[dict]:
        now = datetime.utcnow()
        keep = []
        for d in docs:
            d_val = d.get("published_date") or d.get("Date")
            if not d_val:
                # If no date, keep it to avoid losing potential value, 
                # or could be stricter if user prefers.
                keep.append(d)
                continue
            try:
                dt = pd.to_datetime(d_val, errors="coerce")
                if pd.isna(dt):
                    keep.append(d)
                    continue
                if hasattr(dt, "to_pydatetime"):
                    dt = dt.to_pydatetime()
                # Ensure dt is naive for comparison if now is naive
                if dt.tzinfo is not None:
                    dt = dt.replace(tzinfo=None)
                
                days_old = (now - dt).days
                if days_old <= max_days:
                    keep.append(d)
                else:
                    logger.debug("Filtering out doc older than %s days: %s", max_days, d.get("title", d.get("Id")))
            except Exception:
                keep.append(d)
        return keep
