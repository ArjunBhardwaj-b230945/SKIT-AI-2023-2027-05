"""
pipeline/main.py
================================================================================
Entry points for the API layer (FastAPI routers).

  run_chatbot(user_message, session_id=None)          -> POST /api/chat
  run_itr_pipeline(form16_list, form26as, user_input) -> POST /api/generate-itr
  resume_pipeline(thread_id, corrected_data)          -> POST /api/resume

SESSIONS
--------
Chat: pass session_id=None for a new conversation; the returned session_id must
be sent back on every follow-up. History is loaded from the checkpointer, so only
the NEW message is sent. A session_id with no saved state is treated as new.

ITR: every run gets a thread_id. If the graph pauses (PAN mismatch, CBDT errors)
the response has status="interrupted"; call resume_pipeline with the same
thread_id and the corrected data.

`errors` is append-only in graph state and persists across turns, so run_chatbot
returns only the errors raised by THIS turn.
================================================================================
"""

from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

from langgraph.types import Command

from pipeline.graph import app
from pipeline.state import TaxSathiState
from tax_schemas import Form16Schema, Form26ASSchema, UserProvidedInfo


# ================================================================================
# HELPERS
# ================================================================================

def _blank_state() -> Dict[str, Any]:
    """Every key of TaxSathiState with a neutral default."""
    return {
        "intent":             None,
        "form16_list":        [],
        "form26as":           None,
        "user_input":         None,
        "filing_date_str":    None,
        "reconciled":         None,
        "draft_itr1":         None,
        "pdf_bytes":          None,
        "cbdt_error_summary": None,
        "loop_count":         0,
        "max_loops":          3,
        "messages":           [],
        "query":              None,
        "rag_context":        None,
        "rag_status":         None,
        "sources":            [],
        "prompt_text":        None,
        "chat_response":      None,
        "errors":             [],
        "pipeline_complete":  False,
    }


def _itr_response(thread_id: str, final_state: Dict[str, Any]) -> Dict[str, Any]:
    draft = final_state.get("draft_itr1")
    flags = []
    if draft is not None and draft.flags:
        flags = [
            {"stage": f.stage, "field": f.field, "issue": f.issue, "severity": f.severity.value}
            for f in draft.flags
        ]
    return {
        "thread_id":          thread_id,
        "status":             "complete" if final_state.get("pipeline_complete") else "incomplete",
        "interrupted":        False,
        "interrupt_node":     None,
        "interrupt_message":  None,
        "pdf_bytes":          final_state.get("pdf_bytes"),
        "flags":              flags,
        "blocking_errors":    [f for f in flags if f["severity"] == "error" and f["stage"] == "itr_validation"],
        "errors":             final_state.get("errors", []),
        "cbdt_error_summary": final_state.get("cbdt_error_summary"),
        "loop_count":         final_state.get("loop_count", 0),
    }


def _crash_response(thread_id: str, what: str, exc: Exception) -> Dict[str, Any]:
    r = _itr_response(thread_id, {})
    r.update({"status": "error", "errors": [f"{what} crashed: {type(exc).__name__}: {exc}"]})
    return r


def _interrupt_text(value: Any) -> str:
    """Human-readable text for an interrupt payload (string or dict)."""
    if isinstance(value, dict):
        return str(value.get("errors") or value)
    return str(value)


def _pending_interrupt(thread_id: str) -> Optional[Dict[str, Any]]:
    """If the graph is paused at an interrupt, return {node, value}; else None."""
    config = {"configurable": {"thread_id": thread_id}}
    try:
        snapshot = app.get_state(config)
        if not snapshot.next:
            return None
        for task in getattr(snapshot, "tasks", []):
            interrupts = getattr(task, "interrupts", [])
            if interrupts:
                return {"node": getattr(task, "name", None) or snapshot.next[0],
                        "value": interrupts[0].value}
    except Exception:
        pass
    return None


def _run_itr(thread_id: str, graph_input: Any) -> Dict[str, Any]:
    config = {"configurable": {"thread_id": thread_id}}
    try:
        final_state = app.invoke(graph_input, config=config)
    except Exception as e:
        return _crash_response(thread_id, "Pipeline", e)

    pending = _pending_interrupt(thread_id)
    if pending:
        r = _itr_response(thread_id, final_state)
        r.update({
            "status":            "interrupted",
            "interrupted":       True,
            "interrupt_node":    pending["node"],
            "interrupt_message": _interrupt_text(pending["value"]),
            "pdf_bytes":         None,
        })
        return r
    return _itr_response(thread_id, final_state)


# ================================================================================
# PUBLIC: chatbot
# ================================================================================

def run_chatbot(user_message: str, session_id: Optional[str] = None) -> Dict[str, Any]:
    """
    One chatbot turn.

    Returns {"response": str, "session_id": str, "sources": list, "errors": list}
    where `sources` is [{"law", "reference", "title"}] for grounded answers.
    """
    session_id = session_id or str(uuid.uuid4())
    config = {"configurable": {"thread_id": session_id}}
    new_message = {"role": "user", "content": user_message}

    # Does this thread already have saved state?
    prior_errors = 0
    has_state = False
    try:
        snapshot = app.get_state(config)
        values = getattr(snapshot, "values", None) or {}
        has_state = bool(values)
        prior_errors = len(values.get("errors", []))
    except Exception:
        pass

    if has_state:
        # Only the new message: history is loaded from the checkpointer, and
        # `messages` is append-only. Per-turn fields are reset explicitly.
        graph_input: Dict[str, Any] = {
            "intent":            "chatbot",
            "messages":          [new_message],
            "query":             None,
            "rag_context":       None,
            "rag_status":        None,
            "sources":           [],
            "prompt_text":       None,
            "chat_response":     None,
            "pipeline_complete": False,
        }
    else:
        graph_input = _blank_state()
        graph_input.update({"intent": "chatbot", "messages": [new_message]})

    try:
        final_state = app.invoke(graph_input, config=config)
    except Exception as e:
        return {
            "response":   "I encountered an error. Please try again.",
            "session_id": session_id,
            "sources":    [],
            "errors":     [f"Chatbot pipeline crashed: {type(e).__name__}: {e}"],
        }

    reply = next(
        (m["content"] for m in reversed(final_state.get("messages", []))
         if m.get("role") == "assistant"),
        "I could not generate a response. Please try again.",
    )
    return {
        "response":   reply,
        "session_id": session_id,
        "sources":    final_state.get("sources", []) if final_state.get("rag_status") == "ok" else [],
        "errors":     final_state.get("errors", [])[prior_errors:],
    }


# ================================================================================
# PUBLIC: ITR
# ================================================================================

def run_itr_pipeline(
    form16_list: List[Form16Schema],
    form26as: Form26ASSchema,
    user_input: UserProvidedInfo,
    filing_date_str: Optional[str] = None,
    thread_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Start the ITR generation pipeline.

    Returns a dict with: thread_id, status ("complete" | "incomplete" |
    "interrupted" | "error"), interrupted, interrupt_node, interrupt_message,
    pdf_bytes, flags, blocking_errors, errors, cbdt_error_summary, loop_count.
    Store thread_id: it is needed for resume_pipeline.
    """
    thread_id = thread_id or str(uuid.uuid4())
    state = _blank_state()
    state.update({
        "intent":          "itr_generation",
        "form16_list":     form16_list,
        "form26as":        form26as,
        "user_input":      user_input,
        "filing_date_str": filing_date_str,
    })
    return _run_itr(thread_id, state)


def resume_pipeline(thread_id: str, corrected_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Resume a paused ITR run.

      PAN mismatch (cross_validation):  {"form16_list": [...], "form26as": ...}
      CBDT errors (show_errors):        {"user_input": ..., "form16_list": [...]?, "form26as": ...?}
    Include only the keys that changed. Same return shape as run_itr_pipeline.
    """
    return _run_itr(thread_id, Command(resume=corrected_data))


# ================================================================================
# SMOKE TEST
# ================================================================================

if __name__ == "__main__":
    """
    python -m pipeline.main      (from the repo root)

    Chatbot only. Needs GOOGLE_API_KEY. Without a RAG retriever the bot replies
    that the knowledge base is unavailable; set ALLOW_UNGROUNDED_CHAT=1 to see a
    labelled, ungrounded answer while developing.
    """
    import os

    print("=" * 60)
    print("TaxSathi — pipeline smoke test")
    print("=" * 60)

    if not os.getenv("GOOGLE_API_KEY"):
        print('\nGOOGLE_API_KEY is not set:  $env:GOOGLE_API_KEY = "<key>"\n')
    else:
        r1 = run_chatbot("What is the standard deduction for salaried employees under the new regime?")
        print("\n[1] first message")
        print("   session :", r1["session_id"])
        print("   errors  :", r1["errors"])
        print("   reply   :", r1["response"][:300])

        r2 = run_chatbot("And under the old regime?", session_id=r1["session_id"])
        print("\n[2] follow-up (same session)")
        print("   errors  :", r2["errors"])
        print("   reply   :", r2["response"][:300])

    print("\n" + "=" * 60)