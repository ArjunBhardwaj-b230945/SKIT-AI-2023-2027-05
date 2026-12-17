"""Completeness checker for provisional ITR-1 drafts (Sprint 4: 11-17 Dec 2026).

Checks whether expected provisional ITR-1 draft sections are present and
populated, generates warnings for missing/empty/unverified sections, and keeps
manual review required even when the draft structure is complete.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


class DraftCompletenessError(ValueError):
    """Raised when the input draft structure is invalid."""


DEFAULT_EXPECTED_SECTIONS = (
    "personal_information",
    "salary_schedule",
    "tds_summary",
    "completeness_summary",
    "review_metadata",
)


def _is_section_empty(section_obj: Any) -> bool:
    if section_obj is None:
        return True
    if isinstance(section_obj, dict):
        if "data" in section_obj:
            return _is_section_empty(section_obj["data"])
        return len(section_obj) == 0 or all(v is None for v in section_obj.values())
    if isinstance(section_obj, (list, tuple, str)):
        return len(section_obj) == 0
    return False


def check_draft_completeness(
    draft: dict[str, Any],
    expected_sections: tuple[str, ...] | list[str] = DEFAULT_EXPECTED_SECTIONS,
) -> dict[str, Any]:
    """Inspect a provisional ITR-1 draft for missing, empty, or unverified sections."""
    if not isinstance(draft, dict):
        raise DraftCompletenessError("Draft input must be a JSON object (dict).")

    sections_container = draft.get("sections")
    if not isinstance(sections_container, dict):
        sections_container = draft

    present_sections: list[str] = []
    missing_sections: list[str] = []
    empty_sections: list[str] = []
    unverified_sections: list[str] = []
    warnings: list[dict[str, Any]] = []

    for sec_name in expected_sections:
        if sec_name not in sections_container or sections_container[sec_name] is None:
            missing_sections.append(sec_name)
            warnings.append(
                {
                    "code": "SECTION_MISSING",
                    "section": sec_name,
                    "severity": "high",
                    "message": f"Expected section '{sec_name}' is missing from the provisional draft.",
                }
            )
            continue

        sec_obj = sections_container[sec_name]
        if isinstance(sec_obj, dict) and sec_obj.get("present") is False:
            missing_sections.append(sec_name)
            warnings.append(
                {
                    "code": "SECTION_MARKED_MISSING",
                    "section": sec_name,
                    "severity": "high",
                    "message": f"Section '{sec_name}' is explicitly marked as missing.",
                }
            )
            continue

        present_sections.append(sec_name)

        if _is_section_empty(sec_obj):
            empty_sections.append(sec_name)
            warnings.append(
                {
                    "code": "SECTION_EMPTY",
                    "section": sec_name,
                    "severity": "medium",
                    "message": f"Section '{sec_name}' is present but empty or contains only None values.",
                }
            )

        if isinstance(sec_obj, dict):
            sec_status = str(sec_obj.get("status", "")).lower()
            if sec_status in {"", "present_pending_review", "pending_review", "unverified", "incomplete", "missing"}:
                unverified_sections.append(sec_name)
                warnings.append(
                    {
                        "code": "SECTION_UNVERIFIED",
                        "section": sec_name,
                        "severity": "info",
                        "message": f"Section '{sec_name}' requires manual verification (status: '{sec_status or 'unspecified'}').",
                    }
                )

    is_structurally_complete = len(missing_sections) == 0 and len(empty_sections) == 0

    return {
        "check_type": "itr1_draft_completeness_check",
        "disclaimer": (
            "Completeness check verifies structure only. Manual review remains required even when all expected sections are present."
        ),
        "is_structurally_complete": is_structurally_complete,
        "manual_review_required": True,
        "expected_section_count": len(expected_sections),
        "present_sections": present_sections,
        "missing_sections": missing_sections,
        "empty_sections": empty_sections,
        "unverified_sections": unverified_sections,
        "warning_count": len(warnings),
        "warnings": warnings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Check completeness of a provisional ITR-1 draft JSON.")
    parser.add_argument("--draft", required=True, help="Path to assembled provisional ITR-1 draft JSON.")
    parser.add_argument("--output", help="Optional output path for completeness report JSON.")
    args = parser.parse_args()

    path = Path(args.draft)
    if not path.exists() or not path.is_file():
        print(f"Input Error: Draft file not found: {path}")
        return 2

    try:
        with path.open("r", encoding="utf-8") as f:
            draft_data = json.load(f)
        report = check_draft_completeness(draft_data)
    except (json.JSONDecodeError, DraftCompletenessError) as exc:
        print(f"Input Error: {exc}")
        return 2

    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
