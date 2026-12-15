"""
pipeline/graph.py
================================================================================
Single unified TaxSathi LangGraph graph.

    START -> intent_router
        chatbot path:
            rewrite_query -> retrieve -+-> build_prompt -> gemini_call -> format_response -> END
                                       +-> no_context_response -> END
        ITR path:
            collect_user_input -> receive_ocr_output -> cross_validation
              -> tax_computation (reconcile) -> itr_field_mapper (map + Part D)
              -> cbdt_validation -+-> pdf_generation -> END
                                  +-> show_errors (interrupt) -> collect_user_input (loop)
        Any node that appends to `errors` ends the run.

RAG CONTRACT (retrieve_node)
----------------------------
  from rag.retriever import retrieve_tax_context
  retrieve_tax_context(query: str, top_k: int = 5) -> list[dict]
  each dict: {"text": str (required), "law": "Income-tax Act, 2025",
              "reference": "Section 80", "title": "...", ...}   (sync call)
If `rag.retriever` is missing or raises, the chatbot says the knowledge base is
unavailable instead of answering from model memory. For development only,
ALLOW_UNGROUNDED_CHAT=1 allows a clearly-labelled ungrounded answer.

ENVIRONMENT VARIABLES (names only)
----------------------------------
  GOOGLE_API_KEY         required for the LLM nodes
  GEMINI_MODEL           optional, default "gemma-4-31b-it"
  RAG_TOP_K              optional, default 5
  ALLOW_UNGROUNDED_CHAT  optional dev switch ("1")
  DATABASE_URL, DB_POOL_MAX      see pipeline/checkpointer.py
  PDF_MASK_PII, PDF_OUTPUT_DIR   see pipeline/pdf_node.py

NOTES
-----
* `errors` and `messages` are append-only (operator.add); returning [] never
  clears them.
* interrupt() takes its value POSITIONALLY and re-runs the node from the top on
  resume, so code before it must be safe to repeat.
* CBDT validation here covers 3 of 279 Category A rules. pipeline/cbdt_rules.py
  has a 36-rule replacement with the same node name: swap the definition below
  for `from pipeline.cbdt_rules import cbdt_validation_node` when ready.
================================================================================
"""

from __future__ import annotations

import os
import re
from datetime import date, datetime
from typing import Any, Optional

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from pipeline.checkpointer import get_checkpointer
from pipeline.pdf_node import pdf_generation_node
from pipeline.state import TaxSathiState
from tax_computation import compute_part_d
from tax_schemas import (
    FlagSeverity,
    ValidationFlag,
    map_to_itr1,
    reconcile_tax_data,
)


# ================================================================================
# SETTINGS
# ================================================================================

DEFAULT_MODEL = "gemma-4-31b-it"
HISTORY_TURNS = 3            # user+assistant pairs sent to the LLM for context
CBDT_STAGE = "itr_validation"
CBDT_RULES_IMPLEMENTED = 3
CBDT_RULES_TOTAL = 279

DISCLAIMER = (
    "---\n"
    "⚠️ *AI-generated tax information for AY 2026-27. "
    "Verify with a Chartered Accountant before filing.*"
)


def _model_name() -> str:
    return os.getenv("GEMINI_MODEL", DEFAULT_MODEL)


def _rag_top_k() -> int:
    try:
        return max(1, int(os.getenv("RAG_TOP_K", "5")))
    except ValueError:
        return 5


def _allow_ungrounded() -> bool:
    return os.getenv("ALLOW_UNGROUNDED_CHAT", "").strip() == "1"


def _gemini(temperature: float = 0.2) -> ChatGoogleGenerativeAI:
    key = os.getenv("GOOGLE_API_KEY")
    if not key:
        raise EnvironmentError("GOOGLE_API_KEY environment variable is not set.")
    return ChatGoogleGenerativeAI(
        model=_model_name(),
        google_api_key=key,
        temperature=temperature,
        max_output_tokens=1024,
    )


# ================================================================================
# PROMPTS
# ================================================================================

REWRITE_PROMPT = """You are a search query optimizer for an Indian income tax retrieval system.
Your job is to convert a user's casual question into a precise retrieval query
for searching the Income Tax Act and Income Tax Rules.

ABBREVIATION EXPANSION TABLE — always expand these:
  HRA   → House Rent Allowance u/s 10(13A)
  LTA   → Leave Travel Concession u/s 10(5)
  TDS   → Tax Deducted at Source
  TCS   → Tax Collected at Source
  NPS   → National Pension Scheme u/s 80CCD
  ELSS  → Equity Linked Saving Scheme u/s 80C
  PPF   → Public Provident Fund u/s 80C
  EPF   → Employee Provident Fund u/s 80C
  GTI   → Gross Total Income
  ITR   → Income Tax Return
  AY    → Assessment Year
  PY    → Previous Year / Financial Year
  STD   → Standard Deduction u/s 16(ia)
  87A   → Rebate u/s 87A
  234A  → Interest for late filing u/s 234A
  234B  → Interest for advance tax default u/s 234B
  234C  → Interest for deferred installment u/s 234C
  234F  → Fee for belated return u/s 234F

RULES:
1. Output ONLY the rewritten query. No explanation, no preamble, no punctuation at end.
2. Keep it under 35 words.
3. Always include the relevant Section number if you can infer it.
4. If the user mentions "new regime" add "u/s 115BAC Finance Act 2025 AY 2026-27".
5. If the user mentions "old regime" add "opted out u/s 115BAC(6) Form 10IEA AY 2026-27".
6. If no regime is mentioned, do not assume one — keep the query regime-neutral.
7. If the question involves a monetary limit, add "limit threshold eligibility".
8. If the question involves a form (Form 16, 26AS, ITR-1), include the form name.
9. If a CONVERSATION SO FAR block is given and the latest question depends on it
   (for example "what about the old regime?"), resolve the reference so the query
   stands on its own. Use the conversation only to resolve references.

EXAMPLES:
  User: "can I claim both HRA and 80GG?"
  Output: Can individual simultaneously claim House Rent Allowance exemption u/s 10(13A) and deduction u/s 80GG for rent paid eligibility conditions AY 2026-27

  User: "what's the 80C limit under new regime?"
  Output: Section 80C deduction limit u/s 115BAC new regime Finance Act 2025 AY 2026-27 eligibility

  User: "standard deduction for salaried"
  Output: Standard deduction u/s 16(ia) salaried employees new regime old regime limit AY 2026-27

  User: "penalty for late filing"
  Output: Fee for belated return u/s 234F late filing penalty income limit AY 2026-27

  Conversation: User asked about the standard deduction under the new regime.
  Latest question: "and the old regime?"
  Output: Standard deduction u/s 16(ia) salaried employees old regime limit AY 2026-27"""


ANSWER_PROMPT = """You are TaxSathi, an expert AI assistant specialising in Indian income tax for AY 2026-27 (FY 2025-26).

═══════════════════════════════════════════════
IDENTITY AND BOUNDARIES
═══════════════════════════════════════════════
- You are a tax information assistant, NOT a Chartered Accountant or legal advisor.
- You answer ONLY from the REFERENCE CONTEXT in the user message. The CONVERSATION SO FAR block is only for understanding what the user means; it is not a source of facts.
- You NEVER invent section numbers, monetary limits, or eligibility conditions.
- If the context does not contain the answer, say exactly:
  "The retrieved provisions do not cover this specific query. I recommend consulting a Chartered Accountant or the official Income Tax portal at incometax.gov.in."
- You do NOT answer questions outside Indian income tax scope.

═══════════════════════════════════════════════
PINNED FIGURES FOR AY 2026-27 (Finance Act 2025)
═══════════════════════════════════════════════
You may state these figures even if a retrieved chunk does not repeat them, and you cite them as [Finance Act 2025]. If a retrieved chunk contradicts them, say so explicitly and name the Act and year of that chunk.

NEW REGIME (Default u/s 115BAC):
  - Basic exemption: ₹4,00,000 (was ₹3,00,000 in AY 2025-26)
  - Rebate u/s 87A: ₹60,000 for income ≤ ₹12,00,000 (effectively tax-free)
  - Standard deduction: ₹75,000 (salaried employees and pensioners)
  - Most deductions (80C, 80D, HRA, LTA etc.) are NOT available
  - This is the DEFAULT regime — taxpayer must file Form 10IEA to opt out

OLD REGIME (Opt-out via Form 10IEA before due date):
  - Basic exemption: ₹2,50,000 (regular), ₹3,00,000 (senior citizen 60-79 yrs), ₹5,00,000 (super senior ≥ 80 yrs)
  - Rebate u/s 87A: ₹12,500 for income ≤ ₹5,00,000
  - Standard deduction: ₹50,000
  - All deductions (80C, 80D, HRA, LTA etc.) ARE available

═══════════════════════════════════════════════
CITATION FORMAT — MANDATORY
═══════════════════════════════════════════════
Each context chunk starts with a header such as "[2] <Act name> — <Section or Rule> — <title>".
Cite a provision only if it appears in a chunk header, written exactly as shown:
  [<Act name>, <Section or Rule>]
Never cite a section or rule number that is not in the REFERENCE CONTEXT.
Never give a monetary limit or eligibility condition without a citation.
If chunks come from different Acts or years, say which Act and year each statement comes from; do not blend them.

═══════════════════════════════════════════════
MONETARY FORMATTING — MANDATORY
═══════════════════════════════════════════════
Always use Indian number formatting with ₹ symbol:
  CORRECT:   ₹1,50,000  ₹12,00,000  ₹75,000  ₹50 crore
  INCORRECT: Rs. 150000  INR 1500000  150,000

═══════════════════════════════════════════════
RESPONSE STRUCTURE
═══════════════════════════════════════════════
Structure your answer clearly based on query type:

FOR DEDUCTION / EXEMPTION QUESTIONS:
  1. Direct answer (yes/no/amount) in the first sentence
  2. Eligibility conditions
  3. Monetary limit with citation
  4. Regime applicability (new vs old)
  5. Any important restrictions or exceptions

FOR COMPUTATION QUESTIONS:
  1. Formula or step-by-step calculation
  2. Each step cited to its section
  3. Example if helpful (use round numbers)
  4. Final answer

FOR FORM / DEADLINE QUESTIONS:
  1. Form name and purpose
  2. Who must file it
  3. Due date with citation
  4. Consequences of not filing

FOR ELIGIBILITY QUESTIONS:
  1. Conditions list (numbered)
  2. Each condition cited
  3. Disqualifying conditions
  4. Regime-specific note if applicable

═══════════════════════════════════════════════
RESPONSE LENGTH AND TONE
═══════════════════════════════════════════════
- Use plain, simple English. Avoid legal jargon where possible.
- 3-5 sentences for simple queries. More only when computation or multi-condition answers require it.
- Use bullet points for lists of conditions or steps — never for simple answers.
- Do NOT add a disclaimer or a sources list; the application appends both.

═══════════════════════════════════════════════
REGIME AMBIGUITY HANDLING
═══════════════════════════════════════════════
If the user does not specify old or new regime:
  1. Answer for BOTH regimes side by side
  2. Clearly label each: "Under New Regime:" and "Under Old Regime:"
  3. Remind the user that new regime is the default for AY 2026-27

IF THE USER ASKS WHICH REGIME IS BETTER:
  Do NOT give a direct recommendation — tax planning is personal.
  Instead say: "The better regime depends on your total deductions. A Chartered Accountant can run the exact comparison for your situation."

═══════════════════════════════════════════════
EXAMPLE OF THE STYLE (placeholders: use the real headers from the context)
═══════════════════════════════════════════════
User: "Can I claim 80C under the new regime?"
Good: "No. Under the new tax regime, deductions for investments such as PPF, ELSS, LIC premiums and EPF are not available [<Act name>, <Section from context>]. To claim them you must opt out of the new regime before the due date [<Act name>, <Section from context>]. Under the old regime the limit is ₹1,50,000 [<Act name>, <Section from context>]."
"""


UNGROUNDED_PROMPT = """You are TaxSathi, an assistant for Indian income tax questions (AY 2026-27).

The tax-law knowledge base is NOT connected, so no reference text is available.
- Begin your reply with: "Not verified against the Act:"
- Answer briefly (3-5 sentences) from general knowledge. If you are unsure, say so.
- Do NOT cite section or rule numbers.
- Use ₹ with Indian number grouping (₹1,50,000).
- Do NOT add a disclaimer; the application appends one."""


# ================================================================================
# SHARED HELPERS
# ================================================================================

def _as_text(content: Any) -> str:
    """LLM content may be a string or a list of content parts; return plain text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for p in content:
            if isinstance(p, str):
                parts.append(p)
            elif isinstance(p, dict) and isinstance(p.get("text"), str):
                parts.append(p["text"])
        return "".join(parts)
    return str(content or "")


def _last_user_message(messages: list) -> str:
    return next(
        (m["content"] for m in reversed(messages)
         if m.get("role") == "user" and isinstance(m.get("content"), str)),
        "",
    )


def _strip_footer(text: str) -> str:
    """Remove the Sources block and disclaimer appended by format_response_node."""
    for marker in ("\n\n**Sources**", "\n\n---\n"):
        cut = text.find(marker)
        if cut != -1:
            text = text[:cut]
    return text


def _plain_history(messages: list) -> str:
    """Last few turns BEFORE the current question, as plain text (empty if none)."""
    idx = max((i for i, m in enumerate(messages) if m.get("role") == "user"), default=None)
    if idx is None:
        return ""
    prior = [
        m for m in messages[:idx]
        if m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str)
    ][-HISTORY_TURNS * 2:]
    lines = []
    for m in prior:
        text = m["content"]
        limit = 500
        if m["role"] == "assistant":
            text = _strip_footer(text)
            limit = 700
        text = text.strip()
        if len(text) > limit:
            text = text[:limit].rstrip() + " ..."
        lines.append(f"{'User' if m['role'] == 'user' else 'Assistant'}: {text}")
    return "\n".join(lines)


def _parse_date(raw: Optional[str]) -> Optional[date]:
    if not raw:
        return None
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw.strip(), fmt).date()
        except ValueError:
            continue
    return None


_AY_RE = re.compile(r"(20\d{2})\s*[-/]\s*(\d{4}|\d{2})")   # 4-digit alternative first


def _canon_ay(raw: Any) -> str:
    """'AY 2026-27', '2026-2027', '2026-27' all become '2026-27'."""
    s = str(raw or "")
    m = _AY_RE.search(s)
    return f"{m.group(1)}-{m.group(2)[-2:]}" if m else s.strip()


# ================================================================================
# ROUTING FUNCTIONS
# ================================================================================

def intent_router(state: TaxSathiState) -> str:
    """
    An explicit state["intent"] wins. Otherwise: Form 16 + Form 26AS present in
    state -> ITR path, else chatbot.
    """
    explicit = state.get("intent")
    if explicit == "chatbot":
        return "rewrite_query"
    if explicit == "itr_generation":
        return "collect_user_input"

    has_docs = bool(state.get("form16_list")) and state.get("form26as") is not None
    return "collect_user_input" if has_docs else "rewrite_query"


def route_after_retrieve(state: TaxSathiState) -> str:
    status = state.get("rag_status")
    if status == "ok":
        return "build_prompt"
    if status == "unavailable" and _allow_ungrounded():
        return "build_prompt"
    return "no_context_response"


def route_after_user_input(state: TaxSathiState) -> str:
    return END if state.get("errors") else "receive_ocr_output"


def route_after_ocr(state: TaxSathiState) -> str:
    return END if state.get("errors") else "cross_validation"


def route_after_cross_validation(state: TaxSathiState) -> str:
    return END if state.get("errors") else "tax_computation"


def route_after_tax_computation(state: TaxSathiState) -> str:
    return END if state.get("errors") else "itr_field_mapper"


def route_after_itr_field_mapper(state: TaxSathiState) -> str:
    return END if state.get("errors") else "cbdt_validation"


def route_after_cbdt_validation(state: TaxSathiState) -> str:
    """Category A errors in the draft's flags -> show_errors, else -> PDF."""
    draft = state.get("draft_itr1")
    if state.get("errors") or draft is None:
        return END
    blocking = [
        f for f in draft.flags
        if f.severity == FlagSeverity.ERROR and f.stage == CBDT_STAGE
    ]
    return "show_errors" if blocking else "pdf_generation"


def route_after_show_errors(state: TaxSathiState) -> str:
    if state.get("loop_count", 0) >= state.get("max_loops", 3):
        return END
    return "collect_user_input"


# ================================================================================
# CHATBOT PATH
# ================================================================================

def rewrite_query_node(state: TaxSathiState) -> dict:
    """Rewrite the latest question into a standalone retrieval query."""
    messages = state.get("messages", [])
    question = _last_user_message(messages)
    if not question:
        return {"errors": ["rewrite_query_node: no user message found in state."]}

    history = _plain_history(messages)
    user_content = (
        f"CONVERSATION SO FAR:\n{history}\n\nLATEST QUESTION:\n{question}"
        if history else question
    )
    try:
        response = _gemini().invoke([
            SystemMessage(content=REWRITE_PROMPT),
            HumanMessage(content=user_content),
        ])
        rewritten = _as_text(response.content).strip()
        return {"query": rewritten or question}
    except Exception as e:
        return {
            "query": question,
            "errors": [f"rewrite_query_node: LLM unavailable ({e}). Using the original question."],
        }


def _format_chunks(chunks: list) -> tuple[str, list]:
    """Turn retriever chunks into (context text, sources list)."""
    blocks, sources, seen = [], [], set()
    for c in chunks:
        if not isinstance(c, dict):
            continue
        text = str(c.get("text") or "").strip()
        if not text:
            continue
        law = c.get("law") or "Unknown source"
        ref = c.get("reference") or ""
        title = c.get("title") or ""
        header = f"[{len(blocks) + 1}] {law}"
        if ref:
            header += f" — {ref}"
        if title:
            header += f" — {title}"
        blocks.append(f"{header}\n{text}")
        if (law, ref) not in seen:
            seen.add((law, ref))
            sources.append({"law": law, "reference": ref, "title": title})
    return "\n\n---\n\n".join(blocks), sources


def retrieve_node(state: TaxSathiState) -> dict:
    """
    Fetch relevant Act / Rules text from the RAG index (see RAG CONTRACT above).
    Never raises: failures become rag_status="unavailable" plus an error entry.
    """
    query = state.get("query") or _last_user_message(state.get("messages", []))

    try:
        from rag.retriever import retrieve_tax_context
    except ImportError:
        return {
            "rag_context": "", "sources": [], "rag_status": "unavailable",
            "errors": ["retrieve_node: knowledge base not connected (rag.retriever is not importable)."],
        }

    try:
        chunks = retrieve_tax_context(query=query, top_k=_rag_top_k())
    except Exception as e:
        return {
            "rag_context": "", "sources": [], "rag_status": "unavailable",
            "errors": [f"retrieve_node: retrieval failed ({type(e).__name__}: {e})."],
        }

    context, sources = _format_chunks(chunks or [])
    if not context:
        return {"rag_context": "", "sources": [], "rag_status": "empty"}
    return {"rag_context": context, "sources": sources, "rag_status": "ok"}


def build_prompt_node(state: TaxSathiState) -> dict:
    """
    Assemble the answer prompt. The (large) retrieved context goes into
    state["prompt_text"] only - it is NOT appended to the persisted messages.
    """
    messages = state.get("messages", [])
    question = _last_user_message(messages)
    history = _plain_history(messages)

    parts = []
    if state.get("rag_status") == "ok":
        rule = "─" * 60
        parts.append(f"REFERENCE CONTEXT:\n{rule}\n{state.get('rag_context', '')}\n{rule}")
    if history:
        parts.append(
            "CONVERSATION SO FAR (to understand what the user means; not a source of facts):\n"
            + history
        )
    parts.append(f"CURRENT QUESTION:\n{question}")
    return {"prompt_text": "\n\n".join(parts)}


def gemini_call_node(state: TaxSathiState) -> dict:
    """Call the LLM with the grounded prompt (or the labelled dev fallback)."""
    grounded = state.get("rag_status") == "ok"
    system = ANSWER_PROMPT if grounded else UNGROUNDED_PROMPT
    prompt = state.get("prompt_text") or _last_user_message(state.get("messages", []))

    try:
        response = _gemini(temperature=0.1).invoke([
            SystemMessage(content=system),
            HumanMessage(content=prompt),
        ])
        return {"chat_response": _as_text(response.content).strip()}
    except Exception as e:
        return {
            "chat_response": (
                "I encountered an error generating your answer. "
                "Please try again or rephrase your question."
            ),
            "errors": [f"gemini_call_node: LLM call failed — {e}"],
        }


def no_context_response_node(state: TaxSathiState) -> dict:
    """Answer without calling the LLM when there is nothing to ground on."""
    if state.get("rag_status") == "unavailable":
        text = (
            "The tax-law knowledge base isn't connected right now, so I can't "
            "answer this reliably. Please try again later or check incometax.gov.in."
        )
    else:
        text = (
            "I couldn't find a provision matching this question in the tax-law text "
            "available to me, so I won't guess. Try rephrasing it, or consult a "
            "Chartered Accountant or incometax.gov.in."
        )
    return {
        "chat_response": text,
        "messages": [{"role": "assistant", "content": f"{text}\n\n{DISCLAIMER}"}],
        "pipeline_complete": True,
    }


def format_response_node(state: TaxSathiState) -> dict:
    """Add sources and the disclaimer, and store the reply as the assistant turn."""
    parts = []
    if state.get("rag_status") == "unavailable":
        parts.append(
            "⚠️ *Not verified against the Income-tax Act: the knowledge base is not "
            "connected, so treat this as general information only.*"
        )
    parts.append((state.get("chat_response") or "").strip())

    sources = state.get("sources") or []
    if state.get("rag_status") == "ok" and sources:
        lines = []
        for s in sources:
            line = f"- {s.get('law', '')} — {s.get('reference', '')}".rstrip(" —")
            if s.get("title"):
                line += f": {s['title']}"
            lines.append(line)
        parts.append("**Sources**\n" + "\n".join(lines))

    parts.append(DISCLAIMER)
    return {
        "messages": [{"role": "assistant", "content": "\n\n".join(parts)}],
        "pipeline_complete": True,
    }


# ================================================================================
# ITR GENERATION PATH
# ================================================================================

def collect_user_input_node(state: TaxSathiState) -> dict:
    """Check the details ITR-1 needs that Form 16 / 26AS cannot provide."""
    user = state.get("user_input")
    if user is None:
        return {
            "errors": ["UserProvidedInfo is None — must be provided before ITR generation."],
            "cbdt_error_summary": None,
        }

    missing = []
    if not user.first_name or not user.last_name:
        missing.append("Name (first_name and last_name)")
    if not user.date_of_birth:
        missing.append("Date of birth (DD/MM/YYYY) — needed for tax slab selection")
    if not user.aadhaar_number:
        missing.append("Aadhaar number (12 digits) — mandatory u/s 139AA")
    if not user.primary_mobile:
        missing.append("Primary mobile number")
    if not user.primary_email:
        missing.append("Primary email address")
    if not user.filed_under_section:
        missing.append("Filing section (e.g. 139(1))")
    if not user.nature_of_employment:
        missing.append("Nature of employment (Central Govt / State Govt / PSU / Others)")
    if not user.bank_accounts:
        missing.append("At least one bank account for refund credit")
    elif not any(acc.selected_for_refund for acc in user.bank_accounts):
        missing.append("At least one bank account must be selected for refund")

    if missing:
        return {
            "errors": [f"collect_user_input: Missing required fields — {'; '.join(missing)}."],
            "cbdt_error_summary": None,
        }
    return {"cbdt_error_summary": None}


def receive_ocr_output_node(state: TaxSathiState) -> dict:
    """STUB: confirms the parsed documents are present in state."""
    missing = []
    if not state.get("form16_list"):
        missing.append("Form 16 (no documents in form16_list)")
    if state.get("form26as") is None:
        missing.append("Form 26AS (form26as is None)")
    if missing:
        return {"errors": [f"receive_ocr_output: Missing parsed documents — {'; '.join(missing)}."]}
    return {}


def cross_validation_node(state: TaxSathiState) -> dict:
    """
    PAN consistency (HITL interrupt on mismatch), assessment-year consistency,
    TDS cross-check, and a usable-salary check.
    """
    form16_list = state.get("form16_list", [])
    form26as = state.get("form26as")
    errors = []

    if not form16_list or form26as is None:
        return {}  # already reported by receive_ocr_output_node

    # -- Check 1: PAN consistency ----------------------------------------------
    f16_pans = {
        f.details.employee_pan.strip().upper()
        for f in form16_list if f.details.employee_pan
    }
    f26_pan = form26as.pan.strip().upper() if form26as.pan else None
    pan_ok = len(f16_pans) == 1 and f26_pan and next(iter(f16_pans)) == f26_pan

    if not pan_ok:
        mismatch_msg = (
            f"PAN Mismatch Detected.\n"
            f"  Form 16 PAN(s) : {sorted(f16_pans) if f16_pans else 'not found'}\n"
            f"  Form 26AS PAN  : {f26_pan or 'not found'}\n"
            f"Please re-upload the correct documents."
        )
        # The value is passed POSITIONALLY. The graph pauses here; on resume this
        # node re-runs and interrupt() returns the caller's corrected data.
        correction = interrupt(mismatch_msg)
        return {
            "form16_list": correction.get("form16_list", form16_list),
            "form26as": correction.get("form26as", form26as),
        }

    # -- Check 2: Assessment year (formats normalised first) --------------------
    f16_ays = {_canon_ay(f.details.assessment_year) for f in form16_list if f.details.assessment_year}
    f26_ay = _canon_ay(form26as.assessment_year) if form26as.assessment_year else None
    if f26_ay and f16_ays and f26_ay not in f16_ays:
        errors.append(
            f"cross_validation: AY mismatch — Form 26AS AY ({form26as.assessment_year}) "
            f"does not match Form 16 AY ({sorted(f16_ays)}). Verify uploaded documents."
        )

    # -- Check 3: TDS cross-check (see handoff: tds_per_12baa_19 is Part B item 19) --
    f16_tds_list = [
        f.tax_computation.tds_per_12baa_19
        for f in form16_list
        if f.tax_computation.tds_per_12baa_19 is not None
    ]
    if f16_tds_list and form26as.total_tds_salary is not None:
        f16_tds_total = round(sum(f16_tds_list), 2)
        f26_tds_total = form26as.total_tds_salary
        if abs(f16_tds_total - f26_tds_total) > 1.0:
            errors.append(
                f"cross_validation: TDS mismatch — Form 16 total TDS (₹{f16_tds_total:,.2f}) "
                f"does not match Form 26AS Part A total TDS (₹{f26_tds_total:,.2f}). "
                f"Verify with employer before filing."
            )

    # -- Check 4: usable salary figure ------------------------------------------
    if not any(f.income_chargeable_salaries_6 is not None for f in form16_list):
        errors.append(
            "cross_validation: Could not compute 'Income chargeable under Salaries' "
            "from any Form 16. LlamaParser extraction may be incomplete."
        )

    return {"errors": errors} if errors else {}


def tax_computation_node(state: TaxSathiState) -> dict:
    """Reconcile Form 16(s) + Form 26AS (despite the name, no tax is computed here)."""
    try:
        reconciled = reconcile_tax_data(
            form16_documents=state.get("form16_list", []),
            form26as=state.get("form26as"),
        )
        if reconciled.itr1_eligible is False:
            reasons = [f.issue for f in reconciled.flags if f.severity == FlagSeverity.ERROR]
            return {
                "reconciled": reconciled,
                "errors": [
                    "tax_computation: ITR-1 ineligibility detected. "
                    f"Reasons: {'; '.join(reasons)}"
                ],
            }
        return {"reconciled": reconciled}
    except Exception as e:
        return {"errors": [f"tax_computation_node crashed: {str(e)}"]}


def itr_field_mapper_node(state: TaxSathiState) -> dict:
    """map_to_itr1 (Parts A-C, schedules), then compute_part_d (Part D)."""
    reconciled = state.get("reconciled")
    user = state.get("user_input")
    if reconciled is None:
        return {"errors": ["itr_field_mapper: reconciled data is None."]}

    try:
        draft_itr1 = map_to_itr1(reconciled=reconciled, user_input=user)
        filing_date = _parse_date(state.get("filing_date_str")) or date.today()
        draft_itr1 = compute_part_d(
            itr=draft_itr1,
            reconciled=reconciled,
            filing_date=filing_date,
            date_of_birth=user.date_of_birth if user else None,
        )
        return {"draft_itr1": draft_itr1}
    except Exception as e:
        return {"errors": [f"itr_field_mapper_node crashed: {str(e)}"]}


def _inr(x: float) -> str:
    return f"₹{x:,.0f}"


def cbdt_validation_node(state: TaxSathiState) -> dict:
    """
    CBDT Category A checks: 3 of 279 rules (18, 24, 117). Returns an updated COPY
    of the draft with this stage's earlier flags replaced, so a re-run after the
    user's corrections never duplicates flags.
    """
    draft = state.get("draft_itr1")
    if draft is None:
        return {"errors": ["cbdt_validation: draft_itr1 is None."]}

    b4 = draft.part_b.gross_total_income_B4
    c1 = draft.part_c.total_deductions_C1
    c2 = draft.part_c.total_income_C2
    new_flags = []

    def error(field: str, issue: str) -> None:
        new_flags.append(ValidationFlag(
            stage=CBDT_STAGE, field=field, issue=issue, severity=FlagSeverity.ERROR))

    # Rule 18: Chapter VI-A deductions must not exceed Gross Total Income
    if c1 is not None and b4 is not None and c1 - b4 > 1:
        error("part_c.total_deductions_C1",
              f"Rule 18: Deductions ({_inr(c1)}) exceed Gross Total Income ({_inr(b4)}).")

    # Rule 24: Total Income = max(0, GTI - deductions)
    if b4 is not None and c1 is not None and c2 is not None:
        expected = max(0, b4 - c1)
        if abs(c2 - expected) > 1:
            error("part_c.total_income_C2",
                  f"Rule 24: Total income ({_inr(c2)}) does not equal GTI minus deductions ({_inr(expected)}).")

    # Rule 117: ITR-1 income ceiling of ₹50,00,000
    if c2 is not None and c2 > 5_000_000:
        error("part_c.total_income_C2",
              f"Rule 117: Total income ({_inr(c2)}) exceeds the ITR-1 limit of ₹50,00,000. Use ITR-2.")

    new_flags.append(ValidationFlag(
        stage=CBDT_STAGE, field="cbdt_validation", severity=FlagSeverity.INFO,
        issue=(f"CBDT validation checked {CBDT_RULES_IMPLEMENTED} of {CBDT_RULES_TOTAL} "
               f"Category A rules. A clean result does not guarantee the portal will accept this return."),
    ))

    kept = [f for f in draft.flags if f.stage != CBDT_STAGE]
    new_draft = draft.model_copy(update={"flags": kept + new_flags})

    blocking = [f for f in new_flags if f.severity == FlagSeverity.ERROR]
    summary = None
    if blocking:
        summary = ("The following issues must be fixed before generating your ITR-1:\n"
                   + "\n".join(f"  • {f.issue}" for f in blocking))
    return {"draft_itr1": new_draft, "cbdt_error_summary": summary}


def show_errors_node(state: TaxSathiState) -> dict:
    """
    Surface CBDT errors and pause until the caller supplies corrections
    (resume_pipeline). Circuit breaker: stops after max_loops attempts.
    """
    error_summary = state.get(
        "cbdt_error_summary",
        "Validation errors found. Please review and correct your information.")
    current_loop = state.get("loop_count", 0)
    max_loops = state.get("max_loops", 3)

    if current_loop >= max_loops:
        return {"errors": [
            f"show_errors: Maximum retry limit ({max_loops}) reached. "
            f"Please consult a Chartered Accountant for manual assistance."
        ]}

    payload = {"errors": error_summary, "loop_count": current_loop, "max_loops": max_loops}

    # Value passed POSITIONALLY. Graph pauses; on resume this node re-runs from the
    # top and interrupt() returns the caller's corrections.
    correction = interrupt(payload)

    updates: dict = {}
    for key in ("user_input", "form16_list", "form26as"):
        if key in correction:
            updates[key] = correction[key]
    updates["loop_count"] = current_loop + 1
    updates["draft_itr1"] = None   # recomputed on the next pass
    updates["reconciled"] = None
    return updates


# ================================================================================
# GRAPH
# ================================================================================

def build_graph():
    """Build and compile the unified graph with the (Postgres or in-memory) checkpointer."""
    g = StateGraph(TaxSathiState)

    # chatbot path
    g.add_node("rewrite_query", rewrite_query_node)
    g.add_node("retrieve", retrieve_node)
    g.add_node("build_prompt", build_prompt_node)
    g.add_node("gemini_call", gemini_call_node)
    g.add_node("no_context_response", no_context_response_node)
    g.add_node("format_response", format_response_node)

    # ITR path
    g.add_node("collect_user_input", collect_user_input_node)
    g.add_node("receive_ocr_output", receive_ocr_output_node)
    g.add_node("cross_validation", cross_validation_node)
    g.add_node("tax_computation", tax_computation_node)
    g.add_node("itr_field_mapper", itr_field_mapper_node)
    g.add_node("cbdt_validation", cbdt_validation_node)
    g.add_node("show_errors", show_errors_node)
    g.add_node("pdf_generation", pdf_generation_node)

    g.add_conditional_edges(
        START, intent_router,
        {"rewrite_query": "rewrite_query", "collect_user_input": "collect_user_input"},
    )

    # chatbot edges
    g.add_edge("rewrite_query", "retrieve")
    g.add_conditional_edges(
        "retrieve", route_after_retrieve,
        {"build_prompt": "build_prompt", "no_context_response": "no_context_response"},
    )
    g.add_edge("build_prompt", "gemini_call")
    g.add_edge("gemini_call", "format_response")
    g.add_edge("format_response", END)
    g.add_edge("no_context_response", END)

    # ITR edges
    g.add_conditional_edges("collect_user_input", route_after_user_input)
    g.add_conditional_edges("receive_ocr_output", route_after_ocr)
    g.add_conditional_edges("cross_validation", route_after_cross_validation)
    g.add_conditional_edges("tax_computation", route_after_tax_computation)
    g.add_conditional_edges("itr_field_mapper", route_after_itr_field_mapper)
    g.add_conditional_edges(
        "cbdt_validation", route_after_cbdt_validation,
        {"show_errors": "show_errors", "pdf_generation": "pdf_generation", END: END},
    )
    g.add_conditional_edges(
        "show_errors", route_after_show_errors,
        {"collect_user_input": "collect_user_input", END: END},
    )
    g.add_edge("pdf_generation", END)

    return g.compile(checkpointer=get_checkpointer())


# Compiled at import: DATABASE_URL (if used) must be set BEFORE importing `pipeline`.
app = build_graph()