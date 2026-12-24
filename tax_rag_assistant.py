"""
tax_rag_assistant.py  -  entry point / CLI for TaxSathi RAG (docs + Google web check)

Env vars:
  ANTHROPIC_API_KEY                      answer / judge / rewriter LLMs
  PINECONE_API_KEY [PINECONE_INDEX, PINECONE_CLOUD, PINECONE_REGION, PINECONE_EMBED_MODEL]
  SERPER_API_KEY  (Google results)  or  BRAVE_API_KEY      -> web check (optional)

  python tax_rag_assistant.py build --kb ../knowledge_base --docs ../docs \
        --user-id u1 --form16 f16.md --form26as f26.md
  python tax_rag_assistant.py ask  "What is the surcharge above 1 crore?" --user-id u1 [--debug] [--no-web]
  python tax_rag_assistant.py chat --user-id u1
"""
from __future__ import annotations

import argparse
import os
from typing import Dict, List, Optional

from tax_rag_chunker import load_file
from tax_rag_graph import TaxSathiGraph
from tax_rag_hybrid import HybridRetriever
from tax_rag_llm import ANSWER_MODEL, REWRITER_MODEL, make_llm
from tax_rag_pinecone import PineconeVectorStore
from tax_rag_query_rewriter import QueryRewriter
from tax_rag_retriever import TaxRetriever
from tax_rag_web import WebResearcher, extract_pii_terms, provider_from_env


def expand_paths(paths: Optional[List[str]]) -> List[str]:
    out: List[str] = []
    for p in paths or []:
        if os.path.isdir(p):
            for root, _, files in os.walk(p):
                out += [os.path.join(root, f) for f in sorted(files) if f.lower().endswith((".md", ".txt", ".json"))]
        else:
            out.append(p)
    return out


def _vectors():
    if not os.environ.get("PINECONE_API_KEY"):
        print("WARNING: PINECONE_API_KEY not set -> keyword (BM25) search only.")
        return None
    return PineconeVectorStore.from_env()


def build_graph(index="rag_index.json", use_web=True, mask_pan_for_llm=False) -> TaxSathiGraph:
    bm25 = TaxRetriever.load(index) if os.path.exists(index) else TaxRetriever()
    provider = provider_from_env() if use_web else None
    if use_web and provider is None:
        print("NOTE: no SERPER_API_KEY / BRAVE_API_KEY -> web check disabled.")
    answer_llm = make_llm(ANSWER_MODEL)
    cache: Dict = {}

    def pii_terms(uid):  # this user's own name / employer / address / PAN, taken from their documents
        if uid not in cache:
            cache[uid] = extract_pii_terms(bm25.texts_for(uid)) if uid else []
        return cache[uid]

    return TaxSathiGraph(HybridRetriever(bm25, _vectors()), QueryRewriter(make_llm(REWRITER_MODEL, 700)),
                         web=WebResearcher(provider) if provider else None, answer_llm=answer_llm,
                         pii_terms=pii_terms, mask_pan_for_llm=mask_pan_for_llm)


def _build(args):
    bm25 = TaxRetriever.load(args.index) if os.path.exists(args.index) else TaxRetriever()
    vectors = _vectors()
    batches = [(expand_paths(args.kb), "tax_rules", None), (expand_paths(args.docs), "project_docs", None)]
    if args.user_id:
        bm25.remove_owner(args.user_id)
        if vectors:
            vectors.remove_owner(args.user_id)
        batches += [(expand_paths(args.form16), "form16", args.user_id),
                    (expand_paths(args.form26as), "form26as", args.user_id)]
    total = 0
    for paths, doc_type, owner in batches:
        for p in paths:
            chunks = load_file(p, doc_type=doc_type, owner=owner)
            bm25.add(chunks)
            if vectors:
                vectors.add(chunks)
            total += len(chunks)
            print(f"  {os.path.basename(p)}: {len(chunks)} chunks ({doc_type})")
    bm25.save(args.index)
    print(f"Added {total} chunks. BM25 -> {args.index}" + (f", Pinecone vectors: {vectors.count()}" if vectors else ""))


def _print(out: Dict, debug: bool = False):
    print(out["answer"])
    print(f"\nConfidence: {out['confidence']}  |  verdict: {out['verdict']}  |  preferred: {out['preferred_source']}")
    if out.get("web_query"):
        print(f"Sent to the web (anonymised): \"{out['web_query']}\"")
    if out.get("assumptions"):
        print("Assumptions: " + "; ".join(out["assumptions"]))
    if out.get("reasoning"):
        print(f"Why: {out['reasoning']}")
    if out.get("note"):
        print(f"Note: {out['note']}")
    print("\nSources:")
    for s in out["doc_sources"]:
        print(f"  [{s['label']}] {s['source']} ({s['location']})")
    for s in out["web_sources"]:
        print(f"  [{s['label']}] {'OFFICIAL' if s['official'] else 'unverified'} {s['url']}")
    if out.get("calculation") and debug:
        print("\n--- calculation details ---\n" + out["calculation"]["text"])
    if debug:
        print(f"\n--- debug ---\nrewrite: {out['rewrite']}\nweb query: {out['web_query']}"
              f"\nDOC ANSWER: {out['doc_answer']}\nWEB ANSWER: {out['web_answer']}")


def _ask(args):
    _print(build_graph(args.index, not args.no_web, args.mask_pan).answer(args.question, user_id=args.user_id), args.debug)


def _chat(args):
    g = build_graph(args.index, not args.no_web, args.mask_pan)
    history: List[Dict[str, str]] = []
    while True:
        q = input("\nyou> ").strip()
        if q.lower() in ("", "exit", "quit"):
            break
        out = g.answer(q, user_id=args.user_id, history=history)
        _print(out, args.debug)
        history += [{"role": "user", "content": q}, {"role": "assistant", "content": out["answer"]}]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", default="rag_index.json")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--kb", nargs="*")
    b.add_argument("--docs", nargs="*")
    b.add_argument("--user-id")
    b.add_argument("--form16", nargs="*")
    b.add_argument("--form26as", nargs="*")
    b.set_defaults(fn=_build)
    for name, fn in (("ask", _ask), ("chat", _chat)):
        s = sub.add_parser(name)
        if name == "ask":
            s.add_argument("question")
        s.add_argument("--user-id")
        s.add_argument("--no-web", action="store_true")
        s.add_argument("--mask-pan", action="store_true")
        s.add_argument("--debug", action="store_true")
        s.set_defaults(fn=fn)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
