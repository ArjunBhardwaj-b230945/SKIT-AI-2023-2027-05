"""Provisional ITR-1 draft assembler for TaxSathi (Sprint 4: 11-17 Dec 2026).

Combines available ITR-1-oriented sections into one consistent provisional draft
structure while preserving source references, review statuses, and missing
values as None. Does not perform tax calculations, filing, or eligibility checks.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


class DraftAssemblyError(ValueError):
    """Raised when draft section inputs are malformed or invalid."""


EXPECTED_DRAFT_SECTIONS = (
    "personal_information",
    "salary_schedule",
    "tds_summary",
    "completeness_summary",
    "review_metadata",
)


def _extract_source_references(section: Any) -> dict[str, Any]:
    """Extract source reference metadata without mutating input data."""
    if not isinstance(section, dict):
        return {}
    refs: dict[str, Any] = {}
    for key in (
        "source_file",
        "source_references",
        "source_reference",
        "document_name",
        "page",
        "line",
        "evidence",
    ):
        if key in section and section[key] is not None:
            refs[key] = section[key]
    return refs


def _normalize_section_payload(section_name: str, payload: Any) -> dict[str, Any]:
    """Wrap an available section in a consistent structure preserving None values."""
    if payload is None:
        return {
            "section_name": section_name,
            "present": False,
            "status": "missing",
            "data": None,
            "source_references": {},
            "review_flags": ["section_missing"],
        }

    if not isinstance(payload, dict):
        raise DraftAssemblyError(
            f"Section '{section_name}' must be a dict or None, got {type(payload).__name__}."
        )

    status = payload.get("status") or payload.get("review_status") or "present_pending_review"
    review_flags = list(payload.get("review_flags", [])) if isinstance(payload.get("review_flags"), list) else []
    source_refs = _extract_source_references(payload)

    data_value = payload.get("data", payload)
    if isinstance(data_value, dict):
        is_empty = len(data_value) == 0 or all(v is None for v in data_value.values())
    else:
        is_empty = data_value is None

    if is_empty and "section_empty" not in review_flags:
        review_flags.append("section_empty")
        if status == "present_pending_review":
            status = "incomplete"

    return {
        "section_name": section_name,
        "present": True,
        "status": str(status),
        "data": data_value,
        "source_references": source_refs,
        "review_flags": review_flags,
    }


def assemble_itr1_draft(
    personal_information: dict[str, Any] | None = None,
    salary_schedule: dict[str, Any] | None = None,
    tds_summary: dict[str, Any] | None = None,
    completeness_summary: dict[str, Any] | None = None,
    review_metadata: dict[str, Any] | None = None,
    additional_sections: dict[str, dict[str, Any]] | None = None,
    base_draft: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble a provisional ITR-1 draft from available section payloads.

    Preserves missing values as None (never assumes zero) and keeps manual review
    required for downstream inspection.
    """
    if base_draft is not None and not isinstance(base_draft, dict):
        raise DraftAssemblyError("base_draft must be a dict or None.")
    if additional_sections is not None and not isinstance(additional_sections, dict):
        raise DraftAssemblyError("additional_sections must be a dict or None.")

    raw_sections: dict[str, Any] = {
        "personal_information": personal_information,
        "salary_schedule": salary_schedule,
        "tds_summary": tds_summary,
        "completeness_summary": completeness_summary,
        "review_metadata": review_metadata,
    }

    # Pull fallback sections from base_draft if provided (compatibility with itr1_draft_builder output)
    if base_draft:
        base_container = base_draft.get("sections") if isinstance(base_draft.get("sections"), dict) else base_draft
        for sec_name in EXPECTED_DRAFT_SECTIONS:
            if raw_sections[sec_name] is None and sec_name in base_container:
                raw_sections[sec_name] = base_container[sec_name]

    assembled_sections: dict[str, dict[str, Any]] = {}
    missing_sections: list[str] = []
    warnings: list[dict[str, Any]] = []

    for sec_name, payload in raw_sections.items():
        normalized = _normalize_section_payload(sec_name, payload)
        assembled_sections[sec_name] = normalized
        if not normalized["present"]:
            missing_sections.append(sec_name)
            warnings.append(
                {
                    "code": "MISSING_DRAFT_SECTION",
                    "section": sec_name,
                    "severity": "medium",
                    "message": f"Expected section '{sec_name}' is missing; value preserved as None.",
                }
            )
        elif "section_empty" in normalized["review_flags"]:
            warnings.append(
                {
                    "code": "EMPTY_DRAFT_SECTION",
                    "section": sec_name,
                    "severity": "medium",
                    "message": f"Section '{sec_name}' is present but contains no populated values.",
                }
            )

    if additional_sections:
        for extra_name, extra_payload in additional_sections.items():
            assembled_sections[str(extra_name)] = _normalize_section_payload(str(extra_name), extra_payload)

    all_source_refs: dict[str, dict[str, Any]] = {}
    for sec_name, sec_obj in assembled_sections.items():
        if sec_obj["source_references"]:
            all_source_refs[sec_name] = sec_obj["source_references"]

    draft_status = "assembled_incomplete" if missing_sections else "assembled_pending_manual_review"

    return {
        "draft_type": "provisional_itr1_draft",
        "sprint": "Sprint 4: Draft ITR Generation",
        "disclaimer": (
            "Provisional draft for review only. Not a final, filed, or legally verified ITR. "
            "Does not perform tax calculation, tax filing, or ITR-1 eligibility certification."
        ),
        "draft_status": draft_status,
        "manual_review_required": True,
        "expected_sections": list(EXPECTED_DRAFT_SECTIONS),
        "missing_sections": missing_sections,
        "sections": assembled_sections,
        "source_references": all_source_refs,
        "warnings": warnings,
    }


def _load_json(path_str: str) -> Any:
    path = Path(path_str)
    if not path.exists() or not path.is_file():
        raise DraftAssemblyError(f"Input file not found: {path}")
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as exc:
        raise DraftAssemblyError(f"Invalid JSON in '{path}': {exc}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description="Assemble a provisional ITR-1 draft JSON.")
    parser.add_argument("--base-draft", help="Optional path to existing draft builder JSON.")
    parser.add_argument("--personal", help="Optional path to personal_information JSON.")
    parser.add_argument("--salary", help="Optional path to salary_schedule JSON.")
    parser.add_argument("--tds", help="Optional path to tds_summary JSON.")
    parser.add_argument("--completeness", help="Optional path to completeness_summary JSON.")
    parser.add_argument("--review", help="Optional path to review_metadata JSON.")
    parser.add_argument("--output", help="Optional output path for assembled draft JSON.")
    args = parser.parse_args()

    try:
        draft = assemble_itr1_draft(
            base_draft=_load_json(args.base_draft) if args.base_draft else None,
            personal_information=_load_json(args.personal) if args.personal else None,
            salary_schedule=_load_json(args.salary) if args.salary else None,
            tds_summary=_load_json(args.tds) if args.tds else None,
            completeness_summary=_load_json(args.completeness) if args.completeness else None,
            review_metadata=_load_json(args.review) if args.review else None,
        )
    except DraftAssemblyError as exc:
        print(f"Assembly Error: {exc}")
        return 2

    text = json.dumps(draft, indent=2, ensure_ascii=False)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
