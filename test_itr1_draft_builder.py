import unittest
from itr1_draft_builder import build_itr1_draft

class BuilderTests(unittest.TestCase):
    def test_builds_sections(self):
        data = {"assessment_year":"2026-27","mapped_fields":{"personal_information.pan":{"value":"ABCDE1234F","source_status":"verified"},"income_from_salary.gross_salary":{"value":500000,"source_status":"verified"}}}
        result = build_itr1_draft(data)
        self.assertEqual(result["form"]["personal_information"]["pan"]["value"], "ABCDE1234F")
        self.assertEqual(result["form"]["income_from_salary"]["gross_salary"]["value"], 500000)
    def test_review_checklist(self):
        result = build_itr1_draft({"mapped_fields":{},"missing_fields":["pan"],"fields_requiring_review":["salary_tds"]})
        self.assertEqual(len(result["review_checklist"]), 2)
    def test_no_filing_or_tax_verification(self):
        result = build_itr1_draft({"mapped_fields":{}})
        self.assertFalse(result["filing_performed"])
        self.assertFalse(result["tax_correctness_verified"])

if __name__ == "__main__": unittest.main()
