"""Consolidated tax data review bundle builder for TaxSathi (Sprint 3).

Combines normalized Form 16 fields/statuses, optional completeness report data,
Form 26AS review queue counts, and cross-document consistency results into one
structured JSON review artifact without claiming tax correctness.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from tax_document_consistency_checker import (
    ConsistencyInputError,
    _extract_review_queue_records,
    _extract_source_refs,
    check_tds_consistency,
)


class ReviewBundleInputError(ValueError):
    """Raised when bundle inputs are invalid or malformed."""


def _extract_form16_fields_and_statuses(form16_data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Extract normalized Form 16 field values and per-field review statuses."""
    field_values: dict[str, Any] = {}
    field_statuses: dict[str, str] = {}

    source_dict = form16_data
    for key in ("fields", "normalized_fields", "extracted_fields", "data"):
        if isinstance(form16_data.get(key), dict):
            source_dict = form16_data[key]
            break

    explicit_statuses = form16_data.get("field_statuses") or form16_data.get("review_statuses")
    if isinstance(explicit_statuses, dict):
        for k, v in explicit_statuses.items():
            field_statuses[str(k)] = str(v) if v is not None else "missing_or_unreviewed"

    for field_name, val in source_dict.items():
        if field_name in {"source_file", "page", "page_number", "line", "line_number", "evidence", "field_statuses"}:
            continue
        if isinstance(val, dict):
            extracted_val = val.get("value", val.get("normalized_value", val.get("amount")))
            field_values[field_name] = extracted_val if extracted_val is not None else None
            if field_name not in field_statuses:
                st = val.get("review_status") or val.get("status")
                if st is not None:
                    field_statuses[field_name] = str(st)
                else:
                    field_statuses[field_name] = "present_pending_review" if extracted_val is not None else "missing"
        else:
            field_values[field_name] = val if val is not None else None
            if field_name not in field_statuses:
                field_statuses[field_name] = "present_pending_review" if val is not None else "missing"

    return field_values, field_statuses


def _summarize_26as_statuses(records: list[dict[str, Any]]) -> dict[str, int]:
    """Count Form 26AS candidates grouped by review status without mutating records."""
    counts: Counter[str] = Counter()
    for rec in records:
        status_val = None
        for key in ("review_status", "verification_status", "status", "manual_review_status", "decision"):
            if rec.get(key) is not None and str(rec.get(key)).strip():
                status_val = str(rec.get(key)).strip()
                break
        if status_val is None:
            status_val = "manually_verified" if rec.get("manually_verified") is True else "unreviewed"
        counts[status_val] += 1
    return dict(counts)


def _extract_completeness_info(completeness_report: dict[str, Any] | None) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Extract completeness summary and warnings from optional completeness report."""
    if completeness_report is None:
        return None, []
    if not isinstance(completeness_report, dict):
        raise ReviewBundleInputError("Optional completeness report must be a JSON object when provided.")

    extracted_warnings: list[dict[str, Any]] = []
    for key in ("warnings", "completeness_warnings", "missing_field_warnings", "issues"):
        raw_list = completeness_report.get(key)
        if isinstance(raw_list, list):
            for item in raw_list:
                if isinstance(item, dict):
                    extracted_warnings.append(
                        {
                            "source": "completeness_report",
                            "code": item.get("code", "COMPLETENESS_WARNING"),
                            "message": item.get("message") or item.get("detail") or json.dumps(item, ensure_ascii=False),
                            "field": item.get("field"),
                        }
                    )
                elif item is not None:
                    extracted_warnings.append(
                        {
                            "source": "completeness_report",
                            "code": "COMPLETENESS_WARNING",
                            "message": str(item),
                        }
                    )

    return completeness_report, extracted_warnings


def _collect_source_references(
    form16_data: dict[str, Any],
    queue_records: list[dict[str, Any]],
    consistency_result: dict[str, Any],
) -> list[dict[str, Any]]:
    refs: list[dict[str, Any]] = []
    f16_refs = _extract_source_refs(form16_data)
    if f16_refs:
        refs.append({"document": "form16", **f16_refs})

    for idx, rec in enumerate(queue_records):
        r_refs = _extract_source_refs(rec)
        if r_refs:
            refs.append(
                {
                    "document": "form26as_review_queue",
                    "record_index": idx,
                    "record_id": rec.get("candidate_id") or rec.get("id") or f"record_{idx}",
                    **r_refs,
                }
            )

    if consistency_result.get("form16_source_references"):
        refs.append(
            {
                "document": "consistency_form16",
                **consistency_result["form16_source_references"],
            }
        )
    return refs


def build_review_bundle(
    form16_data: dict[str, Any],
    review_queue_data: Any,
    consistency_result: dict[str, Any] | None = None,
    completeness_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a consolidated JSON review bundle for manual tax data review."""
    if not isinstance(form16_data, dict):
        raise ReviewBundleInputError("Normalized Form 16 input must be a JSON object.")

    try:
        queue_records = _extract_review_queue_records(review_queue_data)
        if consistency_result is None:
            consistency_result = check_tds_consistency(form16_data, review_queue_data)
        elif not isinstance(consistency_result, dict):
            raise ReviewBundleInputError("Consistency result must be a JSON object.")
    except ConsistencyInputError as exc:
        raise ReviewBundleInputError(str(exc)) from exc

    form16_values, form16_statuses = _extract_form16_fields_and_statuses(form16_data)
    queue_status_counts = _summarize_26as_statuses(queue_records)
    completeness_info, completeness_warnings = _extract_completeness_info(completeness_report)

    combined_warnings: list[dict[str, Any]] = []
    for w in consistency_result.get("warnings", []):
        if isinstance(w, dict):
            combined_warnings.append({"source": "consistency_checker", **w})
        else:
            combined_warnings.append({"source": "consistency_checker", "message": str(w)})
    combined_warnings.extend(completeness_warnings)

    manual_review_items: list[dict[str, Any]] = []
    for field_name, status in form16_statuses.items():
        if status.lower() in {"missing", "incomplete", "review_required", "warning"}:
            manual_review_items.append(
                {
                    "category": "form16_field",
                    "field": field_name,
                    "status": status,
                    "value": form16_values.get(field_name),
                }
            )

    for excl in consistency_result.get("excluded_candidates", []):
        manual_review_items.append(
            {
                "category": "form26as_excluded_candidate",
                "record_id": excl.get("record_id"),
                "reasons": excl.get("exclusion_reasons", []),
                "source_references": excl.get("source_references", {}),
            }
        )

    source_references = _collect_source_references(form16_data, queue_records, consistency_result)

    cons_status = consistency_result.get("review_status", "review_required")
    if cons_status == "matched" and not completeness_warnings:
        next_action = (
            "Salary TDS matches verified Form 26AS Section 192 records within tolerance; "
            "review any excluded/unverified Form 26AS items before downstream sprint stages."
        )
    else:
        next_action = consistency_result.get(
            "suggested_next_action",
            "Review warnings, missing/unverified records, and amount differences manually.",
        )

    return {
        "bundle_type": "tax_data_review_bundle",
        "sprint": "Sprint 3: Tax Data Extraction",
        "disclaimer": (
            "Consolidated review bundle for manual inspection only. "
            "Does not constitute tax advice or certify legal/financial correctness."
        ),
        "form16": {
            "extracted_fields": form16_values,
            "field_review_statuses": form16_statuses,
            "completeness": completeness_info,
        },
        "form26as": {
            "total_queue_records": len(queue_records),
            "candidate_counts_by_review_status": queue_status_counts,
            "eligible_verified_section_192_count": consistency_result.get("included_candidate_count", 0),
            "excluded_candidate_count": consistency_result.get("excluded_candidate_count", 0),
            "excluded_candidates": consistency_result.get("excluded_candidates", []),
        },
        "cross_document_tds_comparison": {
            "status": cons_status,
            "form16_salary_tds": consistency_result.get("form16_salary_tds"),
            "verified_section_192_total": consistency_result.get("verified_section_192_total"),
            "difference_amount": consistency_result.get("difference_amount"),
            "tolerance_used": consistency_result.get("tolerance_used"),
        },
        "source_references": source_references,
        "warnings": combined_warnings,
        "items_requiring_manual_review": manual_review_items,
        "suggested_next_review_action": next_action,
    }


def _load_json(path_str: str) -> Any:
    path = Path(path_str)
    if not path.exists() or not path.is_file():
        raise ReviewBundleInputError(f"Input file not found: {path}")
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as exc:
        raise ReviewBundleInputError(f"Invalid JSON in '{path}': {exc}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description="Build consolidated TaxSathi review bundle JSON.")
    parser.add_argument("--form16", required=True, help="Path to normalized Form 16 JSON.")
    parser.add_argument("--review-queue", required=True, help="Path to Form 26AS review queue JSON.")
    parser.add_argument("--consistency", help="Optional path to precomputed consistency result JSON.")
    parser.add_argument("--completeness", help="Optional path to Form 16 completeness report JSON.")
    parser.add_argument("--output", help="Optional output JSON file path.")
    args = parser.parse_args()

    try:
        form16_data = _load_json(args.form16)
        queue_data = _load_json(args.review_queue)
        consistency_data = _load_json(args.consistency) if args.consistency else None
        completeness_data = _load_json(args.completeness) if args.completeness else None
        bundle = build_review_bundle(
            form16_data=form16_data,
            review_queue_data=queue_data,
            consistency_result=consistency_data,
            completeness_report=completeness_data,
        )
    except ReviewBundleInputError as exc:
        print(f"Input Error: {exc}")
        return 2

    output_text = json.dumps(bundle, indent=2, ensure_ascii=False)
    if args.output:
        Path(args.output).write_text(output_text + "\n", encoding="utf-8")
    else:
        print(output_text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
