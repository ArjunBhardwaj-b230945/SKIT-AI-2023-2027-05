import unittest
from tax_data_handoff_validator import validate_handoff

class HandoffTests(unittest.TestCase):
    def test_required_fields_present(self):
        data = {"form16":{"fields":{"pan":{"value":"ABCDE1234F","status":"verified"},"assessment_year":{"value":"2026-27","status":"verified"},"gross_salary":{"value":500000,"status":"verified"}}},"consistency_report":{"status":"matched"}}
        result = validate_handoff(data)
        self.assertTrue(result["ready_for_draft_mapping"])
        self.assertEqual(result["readiness_status"], "ready")
    def test_missing_required_field_blocks(self):
        data = {"form16":{"fields":{"pan":"ABCDE1234F","assessment_year":"2026-27"}}}
        result = validate_handoff(data)
        self.assertFalse(result["ready_for_draft_mapping"])
        self.assertTrue(result["blockers"])
    def test_difference_is_review_item(self):
        data = {"form16":{"fields":{"pan":"ABCDE1234F","assessment_year":"2026-27","gross_salary":500000}},"consistency_report":{"status":"difference_found"}}
        result = validate_handoff(data)
        self.assertTrue(any("difference_found" in x for x in result["review_items"]))
        self.assertFalse(result["tax_correctness_verified"])

if __name__ == "__main__": unittest.main()
