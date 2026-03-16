from __future__ import annotations

import logging
import os
import hashlib
import json
import pickle
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import List

import requests
from dotenv import load_dotenv
from rank_bm25 import BM25Okapi

try:
    import qdrant_client
    from qdrant_client.http.models import Distance, PointStruct, VectorParams
except Exception:
    qdrant_client = None
    Distance = PointStruct = VectorParams = None

load_dotenv()

logger = logging.getLogger(__name__)


class RetrievalSystem:
    def __init__(self, data=None, embedding_model: str = "embed-multilingual-v3.0"):
        self.embedding_model = embedding_model
        self.cohere_client = None

        cohere_key = os.getenv("COHERE_API_KEY")
        if cohere_key and cohere_key != "your_cohere_api_key_here":
            try:
                import cohere

                self.cohere_client = cohere.Client(api_key=cohere_key)
            except Exception as exc:
                logger.warning(
                    "Cohere init failed (%s): %s. Dense/hybrid disabled; fallback=bm25.",
                    type(exc).__name__,
                    exc,
                )
        else:
            logger.info("COHERE_API_KEY missing or placeholder. Dense/hybrid disabled; fallback=bm25.")

        self.brave_api_key = os.getenv("BRAVE_API_KEY")
        self.cache_dir = Path(os.getenv("RETRIEVAL_CACHE_DIR", ".cache/retrieval"))
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_meta_path = self.cache_dir / "index_meta.json"
        self.embedding_cache_dir = self.cache_dir / "embeddings"
        self.embedding_cache_dir.mkdir(parents=True, exist_ok=True)
        self.qdrant_persistent = False
        self.qdrant = self._init_qdrant_client() if qdrant_client else None
        self.collection_name = "threat_reports"

        self.bm25 = None
        self.data_store = []
        self.search_texts = []
        self.tokenized_corpus = []
        self.corpus_terms = set()
        self.dense_doc_limit = 1000

        if data is not None and not data.empty:
            self._index_data(data)

    def _init_qdrant_client(self):
        try:
            client = qdrant_client.QdrantClient(path=str(self.cache_dir / "qdrant"))
            self.qdrant_persistent = True
            return client
        except RuntimeError as exc:
            msg = str(exc).lower()
            if "already accessed by another instance" in msg:
                logger.warning(
                    "Qdrant cache path is locked by another process. Falling back to in-memory Qdrant for this run."
                )
                self.qdrant_persistent = False
                return qdrant_client.QdrantClient(":memory:")
            raise

    def _build_index_signature(self, df) -> str:
        # Stable signature for cache reuse across runs.
        cols = [c for c in ["Id", "Date", "Summary", "Source", "Locations"] if c in df.columns]
        sample = df[cols].fillna("").astype(str).head(self.dense_doc_limit)
        payload = {
            "model": self.embedding_model,
            "rows": int(len(df)),
            "dense_doc_limit": self.dense_doc_limit,
            "sample": sample.to_dict("records"),
        }
        raw = json.dumps(payload, sort_keys=True).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    def _load_cached_signature(self) -> str:
        if not self.qdrant_persistent:
            return ""
        if not self.cache_meta_path.exists():
            return ""
        try:
            meta = json.loads(self.cache_meta_path.read_text())
            return str(meta.get("index_signature", ""))
        except Exception:
            return ""

    def _save_cached_signature(self, signature: str, indexed_points: int = 0, expected_points: int = 0) -> None:
        if not self.qdrant_persistent:
            return
        self.cache_meta_path.write_text(
            json.dumps(
                {
                    "index_signature": signature,
                    "indexed_points": int(indexed_points),
                    "expected_points": int(expected_points),
                }
            )
        )

    def _embeddings_cache_path(self, signature: str) -> Path:
        return self.embedding_cache_dir / f"{signature}.pkl"

    def _load_embeddings_cache(self, signature: str):
        path = self._embeddings_cache_path(signature)
        if not path.exists():
            return None
        try:
            with path.open("rb") as f:
                data = pickle.load(f)
            if not isinstance(data, list):
                return None
            return data
        except Exception as exc:
            logger.warning("Failed to read embedding cache %s: %s", path, exc)
            return None

    def _save_embeddings_cache(self, signature: str, points: List[PointStruct]) -> None:
        path = self._embeddings_cache_path(signature)
        data = [
            {"id": int(p.id), "vector": p.vector, "payload": p.payload}
            for p in points
        ]
        try:
            with path.open("wb") as f:
                pickle.dump(data, f)
        except Exception as exc:
            logger.warning("Failed to write embedding cache %s: %s", path, exc)

    @staticmethod
    def _is_rate_limit_error(exc: Exception) -> bool:
        if exc.__class__.__name__ == "TooManyRequestsError":
            return True
        status = getattr(exc, "status_code", None) or getattr(exc, "status", None)
        if status == 429:
            return True
        msg = str(exc).lower()
        return "429" in msg or "too many requests" in msg or "rate limit" in msg

    def _embed_with_retry(self, texts: List[str], input_type: str):
        try:
            return self.cohere_client.embed(
                texts=texts,
                model=self.embedding_model,
                input_type=input_type,
            )
        except Exception as exc:
            if self._is_rate_limit_error(exc):
                logger.warning(
                    "Cohere rate limit hit (%s). Sleeping 30s and retrying once.",
                    type(exc).__name__,
                )
                time.sleep(30)
                return self.cohere_client.embed(
                    texts=texts,
                    model=self.embedding_model,
                    input_type=input_type,
                )
            raise

    @staticmethod
    def _tokenize(text: str) -> list[str]:
        return re.findall(r"[a-z0-9]+", str(text).lower())

    @staticmethod
    def _extract_inline_fields(summary: str) -> dict:
        out = {}
        for k, v in re.findall(r"(?im)^\s*([A-Za-z][A-Za-z ]{2,40}):\s*(.+?)\s*$", str(summary)):
            key = " ".join(k.lower().split())
            if key in {"victim name", "victim domain", "sector", "industry", "location", "threat actor", "group"}:
                out[key] = v.strip()
        return out

    def _compose_search_text(self, doc: dict) -> str:
        summary = str(doc.get("Summary", ""))
        source = str(doc.get("Source", ""))
        locations = str(doc.get("Locations", ""))
        inline = self._extract_inline_fields(summary)
        parts = [
            summary,
            f"Source: {source}",
            f"Locations: {locations}",
        ]
        if "sector" in inline:
            parts.append(f"Sector: {inline['sector']}")
        if "industry" in inline:
            parts.append(f"Industry: {inline['industry']}")
        if "victim name" in inline:
            parts.append(f"Victim: {inline['victim name']}")
        return "\n".join(p for p in parts if p and p.strip())

    def _index_data(self, df):
        self.data_store = df.to_dict("records")
        self.search_texts = [self._compose_search_text(doc) for doc in self.data_store]
        self.tokenized_corpus = [self._tokenize(text) for text in self.search_texts]
        self.corpus_terms = {tok for doc_toks in self.tokenized_corpus for tok in doc_toks}
        self.bm25 = BM25Okapi(self.tokenized_corpus)

        if not self.cohere_client or not self.qdrant:
            return

        current_signature = self._build_index_signature(df)
        cached_signature = self._load_cached_signature()
        cache_valid = (
            cached_signature == current_signature and self.qdrant.collection_exists(self.collection_name)
        )
        if cache_valid:
            logger.info("Dense index cache hit. Reusing persisted Qdrant collection.")
            return

        if self.qdrant.collection_exists(self.collection_name):
            self.qdrant.delete_collection(self.collection_name)

        self.qdrant.create_collection(
            collection_name=self.collection_name,
            vectors_config=VectorParams(size=1024, distance=Distance.COSINE),
        )

        texts = self.search_texts[: self.dense_doc_limit]
        expected_points = len(texts)

        cached_embeddings = self._load_embeddings_cache(current_signature)
        if cached_embeddings:
            try:
                points = [
                    PointStruct(id=item["id"], vector=item["vector"], payload=item["payload"])
                    for item in cached_embeddings
                ]
                self.qdrant.upsert(collection_name=self.collection_name, points=points)
                self._save_cached_signature(
                    current_signature,
                    indexed_points=len(points),
                    expected_points=expected_points,
                )
                logger.info(
                    "Dense vectors restored from embedding cache: %s points (expected %s).",
                    len(points),
                    expected_points,
                )
                return
            except Exception as exc:
                logger.warning("Failed to restore dense index from embedding cache: %s", exc)

        points: List[PointStruct] = []
        batch_size = 96

        for i in range(0, len(texts), batch_size):
            batch = texts[i : i + batch_size]
            if not batch:
                continue
            try:
                response = self._embed_with_retry(texts=batch, input_type="search_document")
            except Exception as exc:
                logger.warning("Embedding batch failed: %s", exc)
                continue

            for j, emb in enumerate(response.embeddings):
                idx = i + j
                points.append(PointStruct(id=idx, vector=emb, payload=self.data_store[idx]))

        if points:
            self.qdrant.upsert(collection_name=self.collection_name, points=points)
            self._save_embeddings_cache(current_signature, points)
            self._save_cached_signature(
                current_signature,
                indexed_points=len(points),
                expected_points=expected_points,
            )
            logger.info("Dense index cached at %s", self.cache_dir)

    def search_local(self, query: str, top_k: int = 5, method: str = "hybrid") -> list:
        if not self.data_store:
            return []
        if method == "bm25":
            return self._search_bm25(query, top_k)
        if method == "dense":
            return self._search_dense(query, top_k)
        if method == "hybrid":
            return self._search_hybrid(query, top_k)

        logger.warning("Unknown method %s, falling back to bm25", method)
        return self._search_bm25(query, top_k)

    def _search_bm25(self, query: str, top_k: int) -> list:
        query_terms = set(self._tokenize(query))
        if not query_terms or not (query_terms & self.corpus_terms):
            # No lexical evidence for the query in corpus; avoid forced top-k noise.
            return []
        scores = self.bm25.get_scores(self._tokenize(query))
        if len(scores) == 0:
            return []
        top_indices = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:top_k]
        return [self.data_store[i] for i in top_indices]

    def _search_dense(self, query: str, top_k: int) -> list:
        if not self.cohere_client or not self.qdrant:
            logger.info("Dense search unavailable (cohere/qdrant missing). Using bm25.")
            return self._search_bm25(query, top_k)
        try:
            response = self._embed_with_retry(texts=[query], input_type="search_query")
            points = self.qdrant.query_points(
                collection_name=self.collection_name,
                query=response.embeddings[0],
                limit=top_k,
            ).points
            return [p.payload for p in points]
        except Exception as exc:
            logger.warning(
                "Dense search failed at embed/query stage (%s): %s. fallback=bm25. "
                "Check COHERE_API_KEY, cohere SDK version, and embedding model '%s'.",
                type(exc).__name__,
                exc,
                self.embedding_model,
            )
            return self._search_bm25(query, top_k)

    def _search_hybrid(self, query: str, top_k: int) -> list:
        if not self.cohere_client or not self.qdrant:
            logger.info("Hybrid dense stage unavailable (cohere/qdrant missing). Using bm25.")
            return self._search_bm25(query, top_k)

        bm25_scores = self.bm25.get_scores(self._tokenize(query))
        bm25_top = sorted(range(len(bm25_scores)), key=lambda i: bm25_scores[i], reverse=True)[: top_k * 3]

        try:
            response = self._embed_with_retry(texts=[query], input_type="search_query")
            dense = self.qdrant.query_points(
                collection_name=self.collection_name,
                query=response.embeddings[0],
                limit=top_k * 3,
            ).points
        except Exception as exc:
            logger.warning(
                "Hybrid dense stage failed (%s): %s. fallback=bm25. "
                "Check COHERE_API_KEY, cohere SDK version, and embedding model '%s'.",
                type(exc).__name__,
                exc,
                self.embedding_model,
            )
            return self._search_bm25(query, top_k)

        rrf_scores = {}
        k = 60
        for rank, idx in enumerate(bm25_top):
            rrf_scores[idx] = rrf_scores.get(idx, 0.0) + 1.0 / (k + rank + 1)
        for rank, hit in enumerate(dense):
            idx = int(hit.id)
            rrf_scores[idx] = rrf_scores.get(idx, 0.0) + 1.0 / (k + rank + 1)

        top = sorted(rrf_scores.items(), key=lambda x: x[1], reverse=True)[:top_k]
        return [self.data_store[idx] for idx, _ in top if idx < len(self.data_store)]

    @staticmethod
    def _parse_relative_age(value: str):
        if not value:
            return None
        txt = str(value).strip().lower()
        now = datetime.utcnow()
        if txt in {"today", "just now"}:
            return now
        if txt == "yesterday":
            return now - timedelta(days=1)
        m = re.search(
            r"(\d+)\s+(minute|hour|day|week|month|year)s?\s+ago",
            txt,
        )
        if not m:
            return None
        n = int(m.group(1))
        unit = m.group(2)
        if unit == "minute":
            return now - timedelta(minutes=n)
        if unit == "hour":
            return now - timedelta(hours=n)
        if unit == "day":
            return now - timedelta(days=n)
        if unit == "week":
            return now - timedelta(weeks=n)
        if unit == "month":
            return now - timedelta(days=30 * n)
        if unit == "year":
            return now - timedelta(days=365 * n)
        return None

    @staticmethod
    def _parse_date_tokens(text: str) -> list[datetime]:
        out = []
        if not text:
            return out

        # ISO-like explicit dates.
        for y, m, d in re.findall(r"\b(20\d{2})[-/](\d{2})[-/](\d{2})\b", str(text)):
            try:
                out.append(datetime(int(y), int(m), int(d)))
            except Exception:
                continue

        # Month-name dates (e.g., Oct 12, 2025 or October 12, 2025).
        for token in re.findall(r"\b([A-Za-z]{3,9}\s+\d{1,2},?\s*20\d{2})\b", str(text)):
            for fmt in ("%b %d, %Y", "%B %d, %Y", "%b %d %Y", "%B %d %Y"):
                try:
                    out.append(datetime.strptime(token.replace(",", ""), fmt.replace(",", "")))
                    break
                except Exception:
                    continue
        
        # DD Month YYYY (e.g., 12 Oct 2025)
        for token in re.findall(r"\b(\d{1,2}\s+[A-Za-z]{3,9}\s+20\d{2})\b", str(text)):
            for fmt in ("%d %b %Y", "%d %B %Y"):
                try:
                    out.append(datetime.strptime(token, fmt))
                    break
                except Exception:
                    continue
        return out

    @classmethod
    def _parse_web_datetime(cls, value):
        if value is None:
            return None
        if isinstance(value, datetime):
            return value.replace(tzinfo=None)

        text = str(value).strip()
        if not text:
            return None

        rel = cls._parse_relative_age(text)
        if rel:
            return rel

        iso = text.replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(iso)
            return dt.replace(tzinfo=None)
        except Exception:
            pass

        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d"):
            try:
                return datetime.strptime(text, fmt)
            except Exception:
                continue

        tokens = cls._parse_date_tokens(text)
        if tokens:
            return max(tokens)
        return None

    @classmethod
    def _extract_web_datetime(cls, item: dict):
        # 1. Prefer explicit metadata fields when present.
        for key in ("page_age", "age", "date", "published", "published_date", "last_updated", "last_modified"):
            dt = cls._parse_web_datetime(item.get(key))
            if dt:
                return dt

        # 2. Check inner 'article' structure if present (Brave often includes this)
        article = item.get("article")
        if isinstance(article, dict):
            dt = cls._parse_web_datetime(article.get("date"))
            if dt:
                return dt

        # 3. Fallback: infer from textual fields.
        inferred = []
        for key in ("description", "title", "url"):
            val = item.get(key, "")
            if val:
                inferred.extend(cls._parse_date_tokens(str(val)))
        
        # 4. Check extra_snippets for dates
        extra = item.get("extra_snippets", [])
        if isinstance(extra, list):
            for snip in extra:
                inferred.extend(cls._parse_date_tokens(str(snip)))

        # 5. Check meta_url path for ISO-like dates
        meta_url = item.get("meta_url", {})
        if isinstance(meta_url, dict):
            path = meta_url.get("path", "")
            if path:
                inferred.extend(cls._parse_date_tokens(path))

        if inferred:
            return max(inferred)
        return None

    @staticmethod
    def _parse_freshness_range(freshness: str) -> tuple[date, date] | None:
        text = str(freshness or "").strip()
        match = re.fullmatch(r"(20\d{2}-\d{2}-\d{2})to(20\d{2}-\d{2}-\d{2})", text)
        if not match:
            return None
        start = datetime.strptime(match.group(1), "%Y-%m-%d").date()
        end = datetime.strptime(match.group(2), "%Y-%m-%d").date()
        return start, end

    def _filter_web_results_by_freshness(self, docs: list[dict], freshness: str) -> list[dict]:
        date_range = self._parse_freshness_range(freshness)
        if not date_range:
            return docs

        start, end = date_range
        filtered = []
        for doc in docs:
            published_dt = self._parse_web_datetime(doc.get("published_date"))
            if published_dt is None:
                continue
            published_day = published_dt.date()
            if start <= published_day <= end:
                filtered.append(doc)
        return filtered

    def search_web(self, query: str, num_results: int = 5, freshness: str = "", result_filters: str = "") -> list:
        if not self.brave_api_key or self.brave_api_key == "your_brave_api_key_here":
            return []

        url = "https://api.search.brave.com/res/v1/news/search"
        headers = {
            "Accept": "application/json",
            "Accept-Encoding": "gzip",
            "X-Subscription-Token": self.brave_api_key,
        }

        try:
            params = {
                "q": query,
                "count": num_results,
                "extra_snippets": 1,
                "text_decorations": 0,
            }
            if freshness:
                params["freshness"] = freshness

            resp = requests.get(url, headers=headers, params=params, timeout=20)
            resp.raise_for_status()
            payload = resp.json()
        except Exception as exc:
            logger.warning("Brave query failed: %s", exc)
            return []

        out = []
        results = payload.get("results") or payload.get("news", {}).get("results", []) or payload.get("web", {}).get("results", [])
        for rank, item in enumerate(results, start=1):
            published_dt = self._extract_web_datetime(item)
            out.append(
                {
                    "title": item.get("title", ""),
                    "summary": item.get("description", ""),
                    "url": item.get("url", ""),
                    "source": "Brave Web Search",
                    "published_date": (
                        published_dt.isoformat(sep=" ", timespec="seconds")
                        if published_dt
                        else ""
                    ),
                    "_sort_has_date": int(published_dt is not None),
                    "_sort_ts": (published_dt.timestamp() if published_dt else 0),
                    "_web_rank": rank,
                }
            )

        out = self._filter_web_results_by_freshness(out, freshness)

        # Updated sorting: Give a modest boost to dated items, but allow highly 
        # ranked undated items to stay in the mix.
        # Primary: sort has date (dated items first), then by timestamp.
        # But we don't want to completely lose rank info.
        out.sort(key=lambda x: (x["_sort_has_date"], x["_sort_ts"], -x["_web_rank"]), reverse=True)
        for item in out:
            item.pop("_sort_has_date", None)
            item.pop("_sort_ts", None)
            item.pop("_web_rank", None)
        return out
