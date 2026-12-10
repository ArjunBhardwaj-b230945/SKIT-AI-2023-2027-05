import unittest
from itr1_draft_section_validator import validate_draft_sections

class DraftValidatorTests(unittest.TestCase):
    def test_missing_sections_need_review(self):
        result = validate_draft_sections({})
        self.assertEqual(result["status"], "needs_review")
        self.assertGreaterEqual(len(result["issues"]), 3)

    def test_valid_structure_is_flagged_for_manual_review(self):
        draft = {"personal_information": {"pan": {"value": "ABCDE1234F", "review_required": True}},
                 "income_details": {"salary": {"value": 500000, "review_required": True}},
                 "review_checklist": ["Verify source documents"]}
        result = validate_draft_sections(draft)
        self.assertEqual(result["status"], "structure_ready_for_manual_review")
        self.assertTrue(result["review_required"])

    def test_negative_value_is_flagged(self):
        draft = {"personal_information": {"pan": {"value": "X", "review_required": True}},
                 "income_details": {"salary": {"value": -1, "review_required": True}},
                 "review_checklist": ["Review"]}
        self.assertTrue(any("Negative value" in x for x in validate_draft_sections(draft)["issues"]))

if __name__ == "__main__":
    unittest.main()
