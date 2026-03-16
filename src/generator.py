from __future__ import annotations

import datetime
import os
import re
from collections import Counter
from typing import Dict, List

from dotenv import load_dotenv

load_dotenv()


class ReportGenerator:
    def __init__(self):
        gemini_api_key = os.getenv("GEMINI_API_KEY")
        self.model_name = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
        self.client = None

        if not gemini_api_key:
            return

        try:
            from google import genai
        except Exception:
            return

        self.client = genai.Client(api_key=gemini_api_key)

    @staticmethod
    def _extract_inline_fields(summary: str) -> dict:
        out = {}
        for k, v in re.findall(r"(?im)^\s*([A-Za-z][A-Za-z ]{2,40}):\s*(.+?)\s*$", str(summary)):
            key = " ".join(k.lower().split())
            if key in {"victim name", "victim domain", "sector", "industry", "location", "threat actor", "group"}:
                out[key] = v.strip()
        return out

    @staticmethod
    def _infer_attack_type(summary: str) -> str:
        s = str(summary).lower()
        if "ransomware" in s:
            return "ransomware"
        if "data breach" in s or "breach" in s:
            return "data breach"
        if "phishing" in s:
            return "phishing"
        if "ddos" in s:
            return "ddos"
        if "exploit" in s or "vulnerability" in s:
            return "vulnerability/exploit"
        return "unknown"

    @staticmethod
    def _summary_excerpt(summary: str, max_len: int = 220) -> str:
        flat = " ".join(str(summary).split())
        return flat[:max_len] + ("..." if len(flat) > max_len else "")

    @staticmethod
    def _first_sentence(text: str) -> str:
        flat = " ".join(str(text).split())
        if not flat:
            return "Unknown item"
        parts = re.split(r"(?<=[.!?])\s+", flat, maxsplit=1)
        return parts[0].strip() if parts else flat

    def _derive_local_reference_title(self, doc: dict) -> str:
        summary = str(doc.get("Summary", ""))
        inline = self._extract_inline_fields(summary)
        victim = inline.get("victim name", "").strip()
        actor = inline.get("threat actor", inline.get("group", "")).strip()
        attack_type = self._infer_attack_type(summary)

        if victim and attack_type != "unknown":
            return f"{victim} {attack_type.title()} Incident"
        if victim and actor:
            return f"{victim} Incident Attributed to {actor}"

        first_sentence = self._first_sentence(summary.split("\n\n", 1)[0])
        trimmed = re.sub(r"^[Tt]he\s+", "", first_sentence).strip()
        return trimmed[:110] + ("..." if len(trimmed) > 110 else "")

    def _reference_title(self, doc: dict, is_web: bool) -> str:
        if is_web:
            return str(doc.get("title", "Unknown Web Source")).strip() or "Unknown Web Source"
        return self._derive_local_reference_title(doc)

    def _build_reference_lookup(self, context_docs: List[dict], is_web: bool) -> Dict[str, str]:
        return {
            str(i): self._reference_title(doc, is_web=is_web)
            for i, doc in enumerate(context_docs, start=1)
        }

    def _build_references_block(self, context_docs: List[dict], is_web: bool) -> str:
        refs = []
        for i, doc in enumerate(context_docs, start=1):
            title = self._reference_title(doc, is_web=is_web)
            if is_web:
                url = doc.get("url", "")
                refs.append(f"{i}. [{title}]({url})" if url else f"{i}. {title}")
                continue
            refs.append(f"{i}. {title}")
        return "\n".join(refs)

    @staticmethod
    def _strip_preamble_before_title(text: str) -> str:
        marker = "# Title:"
        idx = text.find(marker)
        if idx <= 0:
            return text
        return text[idx:]

    @staticmethod
    def _replace_references_section(text: str, refs_block: str) -> str:
        if "## References" not in text:
            return text.rstrip() + f"\n\n## References\n{refs_block}"
        head, _, _tail = text.partition("## References")
        return head.rstrip() + f"\n\n## References\n{refs_block}"

    @staticmethod
    def _normalize_incident_references(text: str, reference_lookup: Dict[str, str]) -> str:
        def _repl(match: re.Match) -> str:
            idx = match.group(1)
            title = reference_lookup.get(idx, "Unknown item")
            return f"- Reference: [{idx}] {title}"

        return re.sub(r"^- Reference:\s*\[(\d+)\].*$", _repl, text, flags=re.MULTILINE)

    def _build_evidence_catalog(self, context_docs: List[dict], is_web: bool) -> str:
        rows = []
        for i, doc in enumerate(context_docs, start=1):
            if is_web:
                title = doc.get("title", "Unknown")
                summary = doc.get("summary", "")
                url = doc.get("url", "")
                rows.append(
                    f"[{i}] title={title} | attack_type={self._infer_attack_type(summary)} | "
                    f"url={url or 'Unknown'} | summary_excerpt={self._summary_excerpt(summary)}"
                )
                continue

            summary = doc.get("Summary", "")
            inline = self._extract_inline_fields(summary)
            rows.append(
                f"[{i}] id={doc.get('Id', 'Unknown')} | date={doc.get('Date', 'Unknown')} | "
                f"source={doc.get('Source', 'Unknown')} | locations={doc.get('Locations', 'Unknown')} | "
                f"sector={inline.get('sector', 'Unknown')} | industry={inline.get('industry', 'Unknown')} | "
                f"victim={inline.get('victim name', 'Unknown')} | attacker={inline.get('threat actor', inline.get('group', 'Unknown'))} | "
                f"attack_type={self._infer_attack_type(summary)} | summary_excerpt={self._summary_excerpt(summary)}"
            )
        return os.linesep.join(rows)

    def _build_evidence_stats(self, context_docs: List[dict], is_web: bool) -> str:
        if not context_docs:
            return "total_incidents=0"

        attack_types = Counter()
        actors = Counter()
        sources = Counter()
        locations = Counter()

        for doc in context_docs:
            if is_web:
                summary = str(doc.get("summary", ""))
                attack_types[self._infer_attack_type(summary)] += 1
                continue

            summary = str(doc.get("Summary", ""))
            inline = self._extract_inline_fields(summary)
            attack_types[self._infer_attack_type(summary)] += 1
            actor = inline.get("threat actor", inline.get("group", "Unknown")) or "Unknown"
            actors[actor] += 1
            sources[str(doc.get("Source", "Unknown"))] += 1

            loc = str(doc.get("Locations", "Unknown"))
            first_loc = loc.split(",")[0].strip() if loc else "Unknown"
            locations[first_loc or "Unknown"] += 1

        def _top(counter: Counter, n: int = 5) -> str:
            if not counter:
                return "none"
            return ", ".join([f"{k}({v})" for k, v in counter.most_common(n)])

        lines = [
            f"total_incidents={len(context_docs)}",
            f"attack_type_counts={_top(attack_types)}",
        ]
        if not is_web:
            lines.extend(
                [
                    f"top_actors={_top(actors)}",
                    f"top_sources={_top(sources)}",
                    f"top_locations={_top(locations)}",
                ]
            )
        return os.linesep.join(lines)

    def _ensure_report_structure(
        self,
        text: str,
        sector: str,
        context_docs: List[dict],
        is_web: bool,
    ) -> str:
        """Normalize output to required report sections when model returns loose format."""
        if not text:
            text = ""
        text = self._strip_preamble_before_title(text.strip())

        required_markers = [
            "# Title:",
            "- report_date:",
            "- sector:",
            "- timeframe:",
            "## Executive Summary",
            "## Incident Breakdown",
            "## Key Takeaways",
            "## References",
        ]
        if all(m in text for m in required_markers):
            refs_block = self._build_references_block(context_docs=context_docs, is_web=is_web)
            reference_lookup = self._build_reference_lookup(context_docs=context_docs, is_web=is_web)
            text = self._normalize_incident_references(text, reference_lookup=reference_lookup)
            return self._replace_references_section(text, refs_block=refs_block)

        body = text.strip()
        today = datetime.datetime.now().strftime("%Y-%m-%d")
        refs_block = self._build_references_block(context_docs=context_docs, is_web=is_web)
        return (
            f"# Title: {sector} Sector Threat Report\n"
            f"- report_date: {today}\n"
            f"- sector: {sector}\n"
            f"- timeframe: previous quarter\n\n"
            "## Executive Summary\n"
            f"{body if body else 'Insufficient model output. See references and context.'}\n\n"
            "## Incident Breakdown\n"
            "- Incident: Unknown\n"
            "- Date: Unknown\n"
            "- Affected Organization: Unknown\n"
            "- Attacking Group: Unknown\n"
            "- Attack Type: Unknown\n"
            "- Summary: Unable to parse structured incidents from model output.\n"
            "- Reference: [1] See references section\n\n"
            "## Key Takeaways\n"
            "- Review referenced incidents for validated details.\n"
            "- Ensure retrieval coverage is sufficient before final publication.\n"
            "- Increase candidate pool for broader incident coverage.\n\n"
            "## References\n"
            f"{refs_block if refs_block else '1. No references available'}"
        )

    def build_no_sector_evidence_report(self, sector: str, context_docs: List[dict], is_web: bool = False) -> str:
        today = datetime.datetime.now().strftime("%Y-%m-%d")
        refs_block = self._build_references_block(context_docs=context_docs, is_web=is_web)
        return (
            f"# Title: {sector} Sector Threat Report\n"
            f"- report_date: {today}\n"
            f"- sector: {sector}\n"
            "- timeframe: previous quarter\n\n"
            "## Executive Summary\n"
            f"No sector-specific evidence was found in retrieved context for `{sector}`.\n"
            "<!-- sector_evidence_missing: retrieved context lacks sector fields/tokens for requested sector -->\n\n"
            "## Incident Breakdown\n"
            "- No sector-specific incidents can be validated from current retrieval results.\n\n"
            "## Key Takeaways\n"
            "- Retrieval returned documents, but none contained sufficient sector evidence for this request.\n"
            "- Refine the query, increase candidate pool, or switch data source.\n"
            "- Keep strict relevance enabled to avoid unrelated report content.\n\n"
            "## References\n"
            f"{refs_block if refs_block else '1. No references available'}"
        )

    @staticmethod
    def _format_context(context_docs: List[dict], is_web: bool) -> str:
        context_lines = []
        for i, doc in enumerate(context_docs, start=1):
            if is_web:
                title = doc.get("title", "Unknown Web Source")
                summary = doc.get("summary", "")
                url = doc.get("url", "")
                context_lines.append(f"[{i}] Title: {title}\nSummary: {summary}\nURL: {url}")
            else:
                doc_id = doc.get("Id", f"Doc_{i}")
                date = doc.get("Date", "Unknown Date")
                summary = doc.get("Summary", "")
                source = doc.get("Source", "Unknown Source")
                locations = doc.get("Locations", "Unknown Location")
                context_lines.append(
                    f"[{i}] ID: {doc_id} | Date: {date} | Source: {source} | Locations: {locations}\nSummary: {summary}"
                )
        return os.linesep.join(context_lines)

    def generate_report(self, sector: str, context_docs: List[dict], is_web: bool = False) -> str:
        if not self.client:
            return "Error: Gemini API key or SDK not configured."

        from google.genai import types

        context_str = self._format_context(context_docs, is_web=is_web)
        evidence_catalog = self._build_evidence_catalog(context_docs=context_docs, is_web=is_web)
        evidence_stats = self._build_evidence_stats(context_docs=context_docs, is_web=is_web)

        prompt = f"""
You are a Senior Cyber Threat Intelligence Analyst.
Create a sector report for the previous quarter for sector: {sector}.
Use only the context below.

CONTEXT:
{context_str}

EVIDENCE CATALOG (ground-truth hints extracted from context fields):
{evidence_catalog}

EVIDENCE STATS:
{evidence_stats}

Return markdown in this exact structure:

# Title: <short title>
- report_date: {datetime.datetime.now().strftime('%Y-%m-%d')}
- sector: {sector}
- timeframe: previous quarter

## Executive Summary
<3-6 lines summarizing dominant attack patterns, actors, and impact>

## Incident Breakdown
Group incidents by attack type when possible (for example: Ransomware, Data Breach, Fraud, Vulnerabilities).
For each incident, use this bullet format:

### <Attack Type>
- Incident: <short title>
- Date: <YYYY-MM-DD or from context>
- Affected Organization: <victim/entity name or Unknown>
- Attacking Group: <group name or Unknown>
- Attack Type: <ransomware/data breach/etc.>
- Summary: <1-3 lines based only on context>
- Reference: <context item index like [3] followed by the source item title>

Include at least 5 incidents if context allows.

## Key Takeaways
- <security implication 1>
- <security implication 2>
- <security implication 3>

## References
1. <traceable reference from context>
2. <traceable reference from context>

Rules:
- Use only provided context.
- Do not invent attackers, victims, or dates.
- If a field is unavailable in context, write `Unknown`.
- References must be directly traceable to context items.
- The final `## References` section must be a numbered list of source item titles only.
- Prefer explicit values from EVIDENCE CATALOG (sector/industry/victim/attacker/attack_type/date/source/locations).
- For each incident, the Reference index [n] must map to a real context item [n].
- Do not include incidents whose sector context clearly conflicts with "{sector}".
- Avoid generic phrasing; include concrete evidence from EVIDENCE STATS (counts/actors/attack types) where relevant.
- Key takeaways must cite at least one concrete signal (actor, count, source, location, or incident reference).
"""

        try:
            response = self.client.models.generate_content(
                model=self.model_name,
                contents=prompt,
                config=types.GenerateContentConfig(temperature=0.2),
            )
            return self._ensure_report_structure(
                text=response.text or "",
                sector=sector,
                context_docs=context_docs,
                is_web=is_web,
            )
        except Exception as exc:
            return f"Error generating report with {self.model_name}: {exc}"

    def translate_to_english(self, text: str) -> str:
        if not self.client:
            return text
        prompt = (
            "Translate the following query to concise English for cybersecurity retrieval. "
            "Return only the translated query.\n\n"
            f"QUERY:\n{text}"
        )
        try:
            resp = self.client.models.generate_content(model=self.model_name, contents=prompt)
            out = (resp.text or "").strip()
            return out if out else text
        except Exception:
            return text

    def rewrite_retrieval_query(self, question: str, sector_hint: str = "") -> str:
        """Rewrite user question into a compact English retrieval query."""
        base = f"{sector_hint} {question}".strip() if sector_hint else question
        if not self.client:
            # Simple fallback keyword-oriented cleanup.
            tokens = [t for t in str(base).lower().replace("\n", " ").split() if len(t) > 2]
            return " ".join(tokens[:20])

        prompt = (
            "Rewrite the following user question into a concise English search query for cyber threat retrieval. "
            "Return only the rewritten query. Keep key entities, sector hints, attack types, and timeframe hints.\n\n"
            f"QUESTION:\n{base}"
        )
        try:
            resp = self.client.models.generate_content(model=self.model_name, contents=prompt)
            out = (resp.text or "").strip()
            return out if out else base
        except Exception:
            return base

    def answer_question(self, question: str, context_docs: List[dict], is_web: bool = False) -> str:
        if not self.client:
            return "Error: Gemini API key or SDK not configured."

        context_str = self._format_context(context_docs, is_web=is_web)
        evidence_catalog = self._build_evidence_catalog(context_docs=context_docs, is_web=is_web)
        prompt = f"""
You are a cybersecurity analyst assistant.
Answer the question using ONLY the context below.
If the context is insufficient, say that explicitly.
Use concise bullet points and cite context items as [n].
Answer in the same language as the question.

QUESTION:
{question}

CONTEXT:
{context_str}

EVIDENCE CATALOG:
{evidence_catalog}
"""
        try:
            response = self.client.models.generate_content(
                model=self.model_name,
                contents=prompt,
            )
            return response.text
        except Exception as exc:
            return f"Error generating answer with {self.model_name}: {exc}"
