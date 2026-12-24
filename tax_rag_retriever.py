"""
tax_rag_retriever.py
Dependency-free BM25 retriever with tax-domain query expansion and
owner scoping (a user can only retrieve their own docs + the shared KB).
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from typing import Dict, List, Optional, Sequence

from tax_rag_chunker import Chunk

STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "of", "to", "in", "on", "for", "and",
    "or", "what", "which", "how", "do", "does", "i", "me", "it", "this", "that", "be",
    "can", "should", "with", "as", "at", "by", "from", "my", "mine", "our", "please",
}

# Query expansion: user wording -> terms used in the documents
SYNONYMS = {
    "tds": ["tax", "deducted", "source"],
    "tcs": ["tax", "collected", "source"],
    "salary": ["192", "income", "salaries"],
    "refund": ["excess", "paid", "tds"],
    "26as": ["form26as", "annual", "tax", "statement"],
    "ay": ["assessment", "year"],
    "fy": ["financial", "year"],
    "hra": ["house", "rent", "allowance"],
    "pan": ["permanent", "account", "number"],
    "tan": ["deductor", "tax", "deduction", "account", "number"],
    "surcharge": ["surcharge", "slab", "rate"],
}

TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> List[str]:
    return [t for t in TOKEN_RE.findall(text.lower()) if t not in STOPWORDS]


def expand_query(query: str) -> List[str]:
    toks = tokenize(query)
    extra: List[str] = []
    for t in toks:
        extra.extend(SYNONYMS.get(t, []))
    return toks + [e for e in extra if e not in STOPWORDS]


class TaxRetriever:
    def __init__(self, chunks: Optional[Sequence[Chunk]] = None, k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.chunks: List[Chunk] = []
        self._tf: List[Counter] = []
        self._len: List[int] = []
        self._df: Counter = Counter()
        self._avgdl = 0.0
        self._by_key: Dict[tuple, Chunk] = {}
        if chunks:
            self.add(chunks)

    # ---- indexing -------------------------------------------------------
    def add(self, chunks: Sequence[Chunk]):
        for c in chunks:
            toks = tokenize(c.text) + tokenize(c.source)
            tf = Counter(toks)
            self.chunks.append(c)
            self._by_key[(c.owner or "", c.chunk_id)] = c
            self._tf.append(tf)
            self._len.append(len(toks))
            for term in tf:
                self._df[term] += 1
        self._avgdl = (sum(self._len) / len(self._len)) if self._len else 0.0

    def remove_owner(self, owner: str):
        """Drop a user's docs (e.g. when they re-upload)."""
        keep = [c for c in self.chunks if c.owner != owner]
        self.chunks, self._tf, self._len, self._df, self._by_key = [], [], [], Counter(), {}
        self.add(keep)

    def texts_for(self, owner: Optional[str]) -> List[str]:
        return [c.text for c in self.chunks if c.owner == owner]

    def get(self, owner: Optional[str], chunk_id: str) -> Optional[Chunk]:
        return self._by_key.get((owner or "", chunk_id))

    # ---- search ---------------------------------------------------------
    def search(self, query: str, owner: Optional[str] = None, top_k: int = 6,
               doc_types: Optional[Sequence[str]] = None, min_score: float = 0.0,
               scope: str = "both") -> List[Dict]:
        """scope: 'user' (owner's docs only), 'shared' (knowledge base only) or 'both'."""
        q_terms = expand_query(query)
        if not q_terms or not self.chunks:
            return []
        n = len(self.chunks)
        personal = bool(re.search(r"\b(my|mine|our|i)\b", query.lower()))
        scored = []
        for i, c in enumerate(self.chunks):
            if c.owner is not None and c.owner != owner:
                continue  # never leak another user's documents
            if scope == "user" and c.owner is None:
                continue
            if scope == "shared" and c.owner is not None:
                continue
            if doc_types and c.doc_type not in doc_types:
                continue
            tf, dl, score = self._tf[i], self._len[i], 0.0
            for term in q_terms:
                f = tf.get(term, 0)
                if not f:
                    continue
                idf = math.log(1 + (n - self._df[term] + 0.5) / (self._df[term] + 0.5))
                score += idf * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / (self._avgdl or 1)))
            if score > 0 and personal and c.owner is not None:
                score *= 1.2  # "my TDS" -> prefer the user's own documents
            if score > min_score:
                scored.append((score, c))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [{"score": round(s, 3), **c.to_dict()} for s, c in scored[:top_k]]

    # ---- persistence ----------------------------------------------------
    def save(self, path: str):
        with open(path, "w", encoding="utf-8") as f:
            json.dump([c.to_dict() for c in self.chunks], f, ensure_ascii=False)

    @classmethod
    def load(cls, path: str) -> "TaxRetriever":
        with open(path, "r", encoding="utf-8") as f:
            return cls([Chunk(**d) for d in json.load(f)])
