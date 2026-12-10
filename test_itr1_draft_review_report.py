import unittest
from itr1_draft_review_report import build_review_report

class ReviewReportTests(unittest.TestCase):
    def test_reports_missing_values_and_checklist(self):
        result = build_review_report({"personal_information": {"pan": {"value": None}},
                                      "income_details": {}, "review_checklist": []})
        self.assertGreaterEqual(result["pending_count"], 2)
        self.assertFalse(result["final_signoff"])

    def test_reports_review_required_fields(self):
        result = build_review_report({"personal_information": {"pan": {"value": "X", "review_required": True}},
                                      "income_details": {}, "review_checklist": ["Check"]})
        self.assertIn("Review personal_information.pan.", result["pending_items"])

    def test_empty_pending_items_status(self):
        result = build_review_report({"personal_information": {}, "income_details": {}, "review_checklist": ["Done"]})
        self.assertEqual(result["overall_status"], "ready_for_manual_review_signoff")

if __name__ == "__main__":
    unittest.main()
