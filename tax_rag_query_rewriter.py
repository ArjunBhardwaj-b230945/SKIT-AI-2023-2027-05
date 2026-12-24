"""
tax_rag_query_rewriter.py
LLM query rewriter. Turns a raw (often vague / follow-up) user message into:
  - standalone_question : pronouns / "what about last year?" resolved from chat history
  - search_queries      : 1-3 queries phrased with the vocabulary the documents use
  - scope               : user_docs | tax_rules | both   (which document set to search)
  - web_query           : anonymised web search query (numbers kept, identity removed) - for EVERY question
  - calc                : structured request if the user wants a tax amount computed, else null

It never answers the question. If there is no LLM or the output is malformed it falls back to
the original question (and a regex calc extractor), so retrieval never breaks.
"""
from __future__ import annotations

import json
import re
from typing import Callable, Dict, List, Optional

from tax_calculator import extract_calc_from_text, normalize_calc_request

REWRITER_SYSTEM = """You prepare questions for a retrieval system over Indian income-tax documents:
the user's own Form 16 / Form 26AS and tax rules (sections, slabs, surcharge, TDS rates), plus a web check.

Given CHAT HISTORY and the LATEST QUESTION, return ONLY a JSON object:
{"standalone_question": "...", "search_queries": ["...", "..."], "scope": "user_docs" | "tax_rules" | "both",
 "web_query": "...", "calc": null | {...}}

Rules:
- standalone_question: the latest question made self-contained using the history (resolve "it", "that", "and last year?").
- search_queries: 1-3 short queries using document vocabulary (TDS, tax deducted at source, Section 192, gross salary, TAN, assessment year, Form 16 Part A/B, Form 26AS, surcharge slab). Different wording in each.
- scope: "user_docs" if it asks about the user's own figures ("my TDS"); "tax_rules" if general law/rates; otherwise "both".
- web_query: ALWAYS provide one. A short search-engine query that checks the relevant Indian income-tax rule, rate or procedure (add "India income tax" and the FY/AY if known). KEEP the numeric figures the user stated (salary, tax paid, deductions, regime, year) because they are needed. It must contain NO identity information: no names, employer names, addresses, phone numbers, email, PAN, TAN, Aadhaar, bank details.
- calc: set ONLY if the user wants a tax amount computed from figures (e.g. "my salary is 18 lakh, how much tax is cut?", "which regime is better for me?"). Otherwise null. Fields (omit what the user did not give; never invent values; use the chat history for figures the user gave earlier):
  {"gross_salary": number, "salary_period": "annual"|"monthly", "fy": "2026-27", "regime": "new"|"old"|"both", "age": number,
   "other_income": number, "basic_salary": number, "hra_received": number, "rent_paid": number (annual), "metro": true|false,
   "deductions": {"80C": n, "80D": n, "80CCD1B": n, "80CCD2": n, "home_loan_interest": n, "hra_exemption": n, "professional_tax": n, "other": n}}
  All amounts are full rupee numbers (12 lakh = 1200000, 1.5 crore = 15000000). Deductions are annual.
- Do NOT answer the question. Output JSON only, no prose, no code fences."""

VALID_SCOPES = {"user_docs", "tax_rules", "both"}


def _parse(raw: str) -> Optional[Dict]:
    raw = raw.strip()
    raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.M).strip()
    m = re.search(r"\{.*\}", raw, flags=re.S)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


class QueryRewriter:
    def __init__(self, llm: Optional[Callable[[str, str], Optional[str]]] = None, max_queries: int = 3,
                 history_turns: int = 4):
        self.llm = llm
        self.max_queries = max_queries
        self.history_turns = history_turns

    @staticmethod
    def _fallback(question: str, reason: str) -> Dict:
        return {"standalone_question": question, "search_queries": [question], "scope": "both",
                "web_query": question, "calc": extract_calc_from_text(question),
                "rewritten": False, "reason": reason}

    def rewrite(self, question: str, history: Optional[List[Dict[str, str]]] = None) -> Dict:
        """history: [{"role": "user"|"assistant", "content": "..."}] oldest first."""
        if not self.llm:
            return self._fallback(question, "no llm")
        turns = (history or [])[-self.history_turns * 2:]
        hist = "\n".join(f"{t['role'].upper()}: {t['content'][:500]}" for t in turns) or "(none)"
        try:
            raw = self.llm(REWRITER_SYSTEM, f"CHAT HISTORY:\n{hist}\n\nLATEST QUESTION: {question}")
        except Exception as e:  # network / API error must not break the assistant
            return self._fallback(question, f"llm error: {type(e).__name__}")
        data = _parse(raw) if raw else None
        if not data:
            return self._fallback(question, "unparseable output")

        standalone = data.get("standalone_question")
        standalone = standalone.strip() if isinstance(standalone, str) and standalone.strip() else question
        queries = [q.strip() for q in data.get("search_queries", []) if isinstance(q, str) and q.strip()]
        queries = [standalone] + [q for q in queries if q.lower() != standalone.lower()]
        scope = data.get("scope") if data.get("scope") in VALID_SCOPES else "both"
        wq = data.get("web_query")
        wq = wq.strip() if isinstance(wq, str) and wq.strip() else standalone
        return {"standalone_question": standalone, "search_queries": queries[: self.max_queries + 1],
                "scope": scope, "web_query": wq, "calc": normalize_calc_request(data.get("calc")),
                "rewritten": True, "reason": "ok"}
