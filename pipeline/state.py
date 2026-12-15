"""
pipeline/state.py
================================================================================
Shared state for the single unified TaxSathi LangGraph graph. Both the chatbot
path and the ITR generation path read from and write to this one object.

Data shape only - no logic here.

Reducers: `messages` and `errors` are APPEND-ONLY (operator.add). A node cannot
clear them by returning []. With a persistent checkpointer they also survive
across turns of the same thread, so callers must slice off earlier entries
(see run_chatbot in main.py).
================================================================================
"""

import operator
from typing import Annotated, Any, Dict, List, Optional, TypedDict

from tax_schemas import (
    Form16Schema,
    Form26ASSchema,
    ITR1Schema,
    ReconciledTaxData,
    UserProvidedInfo,
)


class TaxSathiState(TypedDict):

    # -- Routing ---------------------------------------------------------------
    intent: Optional[str]                    # "chatbot" | "itr_generation"

    # -- ITR pipeline: inputs --------------------------------------------------
    form16_list: List[Form16Schema]          # one per employer
    form26as: Optional[Form26ASSchema]
    user_input: Optional[UserProvidedInfo]
    filing_date_str: Optional[str]           # DD/MM/YYYY, for 234A/B/F

    # -- ITR pipeline: intermediate outputs ------------------------------------
    reconciled: Optional[ReconciledTaxData]
    draft_itr1: Optional[ITR1Schema]
    pdf_bytes: Optional[bytes]

    # -- ITR loop control ------------------------------------------------------
    cbdt_error_summary: Optional[str]
    loop_count: int
    max_loops: int

    # -- Chatbot ---------------------------------------------------------------
    messages: Annotated[List[dict], operator.add]   # real user/assistant turns only
    query: Optional[str]                     # rewritten retrieval query
    rag_context: Optional[str]               # formatted chunks (NOT stored in messages)
    rag_status: Optional[str]                # "ok" | "empty" | "unavailable"
    sources: List[Dict[str, Any]]            # [{"law", "reference", "title"}]
    prompt_text: Optional[str]               # assembled prompt for the answer call
    chat_response: Optional[str]

    # -- Shared ----------------------------------------------------------------
    errors: Annotated[List[str], operator.add]
    pipeline_complete: bool