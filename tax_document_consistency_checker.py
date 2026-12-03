"""Cross-document consistency checker for TaxSathi (Sprint 3: 20-26 Nov 2026).

Compares normalized Form 16 salary TDS against manually verified Form 26AS
Section 192 records in a review-oriented report without claiming tax or legal
correctness.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any


class ConsistencyInputError(ValueError):
    """Raised when input JSON or top-level structure is invalid."""


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _parse_amount(value: Any) -> float | None:
    """Parse a numeric amount without converting missing/invalid values to 0.0."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    if isinstance(value, str):
        cleaned = value.strip().replace(",", "").replace("₹", "").replace("INR", "")
        if not cleaned:
            return None
        try:
            parsed = float(cleaned)
            return parsed if math.isfinite(parsed) else None
        except ValueError:
            return None
    return None


def _extract_source_refs(record: dict[str, Any]) -> dict[str, Any]:
    """Preserve document, page, line, TAN, date, and evidence metadata."""
    refs: dict[str, Any] = {}
    candidate_keys = [
        "source_file",
        "document_name",
        "file_name",
        "page",
        "page_number",
        "line",
        "line_number",
        "source_line",
        "evidence",
        "raw_text",
        "tan",
        "deductor_tan",
        "date",
        "transaction_date",
        "candidate_id",
        "id",
    ]
    for key in candidate_keys:
        if key in record and record[key] is not None:
            refs[key] = record[key]

    nested_source = record.get("source") or record.get("source_reference") or record.get("evidence_ref")
    if isinstance(nested_source, dict):
        for k, v in nested_source.items():
            if v is not None and k not in refs:
                refs[k] = v
    return refs


def _extract_form16_salary_tds(form16_data: dict[str, Any]) -> tuple[float | None, dict[str, Any]]:
    """Extract salary TDS and source metadata from normalized Form 16 data."""
    source_refs = _extract_source_refs(form16_data)

    containers = [form16_data]
    for container_key in ("fields", "normalized_fields", "extracted_fields", "data"):
        nested = form16_data.get(container_key)
        if isinstance(nested, dict):
            containers.append(nested)

    tds_keys = [
        "salary_tds",
        "tds_on_salary",
        "total_tds_deducted",
        "tds_deducted",
        "tax_deducted_at_source",
        "tds",
    ]

    for container in containers:
        for key in tds_keys:
            if key in container:
                val = container[key]
                if isinstance(val, dict):
                    amount = _parse_amount(val.get("value", val.get("amount", val.get("normalized_value"))))
                    for ref_key in ("source_file", "page", "page_number", "line", "line_number", "evidence"):
                        if ref_key in val and val[ref_key] is not None:
                            source_refs[ref_key] = val[ref_key]
                    return amount, source_refs
                amount = _parse_amount(val)
                return amount, source_refs

    return None, source_refs


def _normalize_section(record: dict[str, Any]) -> str:
    for key in ("section", "section_code", "tds_section", "sec"):
        val = record.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip().upper().replace("SEC.", "").replace("SECTION", "").strip()
    return ""


def _is_section_192(section_str: str) -> bool:
    if not section_str:
        return False
    compact = section_str.replace(" ", "")
    return compact == "192" or (not compact.startswith("192A") and "192" in compact.split("/"))


def _is_manually_verified(record: dict[str, Any]) -> bool:
    """Check explicit manual verification markers without inferring from unverified states."""
    if record.get("manually_verified") is True or record.get("is_manually_verified") is True:
        return True

    for status_key in ("review_status", "verification_status", "status", "manual_review_status", "decision"):
        val = record.get(status_key)
        if isinstance(val, str):
            normalized = val.strip().lower()
            if normalized in {
                "manually_verified",
                "verified_manual",
                "verified",
                "approved",
                "confirmed",
            }:
                return True

    return False


def _extract_candidate_amount(record: dict[str, Any]) -> float | None:
    amount_keys = [
        "candidate_amount",
        "tds_amount",
        "amount",
        "tax_deducted",
        "deducted_amount",
        "normalized_amount",
        "value",
    ]
    for key in amount_keys:
        if key in record:
            parsed = _parse_amount(record[key])
            if parsed is not None:
                return parsed
    return None


def _extract_review_queue_records(review_queue: Any) -> list[dict[str, Any]]:
    if isinstance(review_queue, list):
        records = review_queue
    elif isinstance(review_queue, dict):
        for key in ("items", "candidates", "records", "review_items", "queue", "entries"):
            if isinstance(review_queue.get(key), list):
                records = review_queue[key]
                break
        else:
            raise ConsistencyInputError(
                "Form 26AS review queue object missing a list of records (expected 'items', 'candidates', or 'records')."
            )
    else:
        raise ConsistencyInputError("Form 26AS review queue must be a JSON list or object containing candidate records.")

    validated: list[dict[str, Any]] = []
    for idx, item in enumerate(records):
        if not isinstance(item, dict):
            raise ConsistencyInputError(f"Review queue record at index {idx} must be a JSON object.")
        validated.append(item)
    return validated


def check_tds_consistency(
    form16_data: dict[str, Any],
    review_queue_data: Any,
    tolerance: float = 1.0,
) -> dict[str, Any]:
    """Compare Form 16 salary TDS against manually verified Form 26AS Section 192 records."""
    if not isinstance(form16_data, dict):
        raise ConsistencyInputError("Normalized Form 16 input must be a JSON object.")
    if not _is_number(tolerance) or tolerance < 0:
        raise ConsistencyInputError("Tolerance must be a non-negative finite number.")

    records = _extract_review_queue_records(review_queue_data)
    form16_tds, form16_refs = _extract_form16_salary_tds(form16_data)

    included_candidates: list[dict[str, Any]] = []
    excluded_candidates: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    for idx, rec in enumerate(records):
        rec_id = rec.get("candidate_id") or rec.get("id") or f"record_{idx}"
        section_norm = _normalize_section(rec)
        verified = _is_manually_verified(rec)
        amount = _extract_candidate_amount(rec)
        refs = _extract_source_refs(rec)

        reasons: list[str] = []
        if not _is_section_192(section_norm):
            detected_sec = section_norm if section_norm else "missing"
            reasons.append(f"not_section_192 (detected section: '{detected_sec}')")
        if not verified:
            reasons.append("not_manually_verified")
        if amount is None:
            reasons.append("missing_or_invalid_candidate_amount")

        if reasons:
            excluded_candidates.append(
                {
                    "record_id": rec_id,
                    "section": section_norm or None,
                    "manually_verified": verified,
                    "amount": amount,
                    "exclusion_reasons": reasons,
                    "source_references": refs,
                }
            )
        else:
            assert amount is not None
            included_candidates.append(
                {
                    "record_id": rec_id,
                    "section": "192",
                    "manually_verified": True,
                    "amount": round(amount, 2),
                    "source_references": refs,
                }
            )

    verified_sec192_total: float = (
        round(sum(item["amount"] for item in included_candidates), 2)
        if included_candidates
        else 0.0
    )

    difference_amount: float | None = None
    review_status: str
    suggested_next_action: str

    if form16_tds is None:
        review_status = "review_required"
        difference_amount = None
        suggested_next_action = (
            "Form 16 salary TDS is missing or non-numeric (not treated as zero); "
            "manually inspect Form 16 extraction and Form 26AS Section 192 entries."
        )
        warnings.append(
            {
                "code": "MISSING_FORM16_SALARY_TDS",
                "severity": "high",
                "message": "Form 16 salary TDS is missing; difference cannot be calculated and zero was not assumed.",
                "source_references": form16_refs,
            }
        )
    elif not included_candidates:
        review_status = "review_required"
        difference_amount = round(form16_tds - 0.0, 2)
        suggested_next_action = (
            "No manually verified Form 26AS Section 192 records available; "
            "complete manual verification of Section 192 candidates before proceeding."
        )
        warnings.append(
            {
                "code": "NO_VERIFIED_SECTION_192_RECORDS",
                "severity": "medium",
                "message": "No candidates met all eligibility criteria (Section 192, manually verified, valid amount).",
            }
        )
    else:
        difference_amount = round(form16_tds - verified_sec192_total, 2)
        if abs(difference_amount) <= float(tolerance):
            review_status = "matched"
            suggested_next_action = (
                "Extracted Form 16 salary TDS matches manually verified Form 26AS Section 192 total within "
                f"tolerance ({tolerance}); proceed to consolidated review bundle check."
            )
        else:
            review_status = "difference_found"
            suggested_next_action = (
                "Difference detected between Form 16 salary TDS and manually verified Form 26AS Section 192 total; "
                "manually review TAN entries, dates, and unverified/excluded records."
            )
            warnings.append(
                {
                    "code": "SALARY_TDS_MISMATCH",
                    "severity": "high",
                    "message": (
                        f"Form 16 salary TDS ({form16_tds}) differs from verified Section 192 total "
                        f"({verified_sec192_total}) by {difference_amount}."
                    ),
                }
            )

    if excluded_candidates:
        warnings.append(
            {
                "code": "EXCLUDED_26AS_CANDIDATES_PRESENT",
                "severity": "info",
                "message": f"{len(excluded_candidates)} Form 26AS candidate(s) were excluded from the verified Section 192 total.",
            }
        )

    return {
        "review_scope": "salary_tds_section_192_consistency",
        "disclaimer": (
            "Review aid only. Does not assert legal, statutory, or financial correctness of extracted tax or TDS amounts."
        ),
        "review_status": review_status,
        "tolerance_used": float(tolerance),
        "form16_salary_tds": round(form16_tds, 2) if form16_tds is not None else None,
        "form16_source_references": form16_refs,
        "verified_section_192_total": verified_sec192_total,
        "difference_amount": difference_amount,
        "included_candidate_count": len(included_candidates),
        "excluded_candidate_count": len(excluded_candidates),
        "included_candidates": included_candidates,
        "excluded_candidates": excluded_candidates,
        "warnings": warnings,
        "suggested_next_action": suggested_next_action,
    }


def load_json_file(path_str: str) -> Any:
    path = Path(path_str)
    if not path.exists() or not path.is_file():
        raise ConsistencyInputError(f"Required input file not found: {path}")
    try:
        with path.open("r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as exc:
        raise ConsistencyInputError(f"Invalid JSON in file '{path}': {exc}") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description="Check consistency between Form 16 salary TDS and Form 26AS Sec 192.")
    parser.add_argument("--form16", required=True, help="Path to normalized Form 16 JSON file.")
    parser.add_argument("--review-queue", required=True, help="Path to Form 26AS review queue JSON file.")
    parser.add_argument("--tolerance", type=float, default=1.0, help="Acceptable rounding difference (default: 1.0).")
    parser.add_argument("--output", help="Optional path to write consistency report JSON.")
    args = parser.parse_args()

    try:
        form16_data = load_json_file(args.form16)
        queue_data = load_json_file(args.review_queue)
        report = check_tds_consistency(form16_data, queue_data, tolerance=args.tolerance)
    except ConsistencyInputError as exc:
        print(f"Input Error: {exc}")
        return 2

    serialized = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output:
        Path(args.output).write_text(serialized + "\n", encoding="utf-8")
    else:
        print(serialized)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
