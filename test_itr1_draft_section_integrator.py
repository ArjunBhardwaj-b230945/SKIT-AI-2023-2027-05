import unittest
from itr1_draft_section_integrator import integrate_draft_sections

class DraftSectionIntegratorTests(unittest.TestCase):
    def test_integrates_all_supplied_sections(self):
        result = integrate_draft_sections(taxpayer_profile={"pan": "ABCDE1234F"},
            salary_schedule={"gross_salary": 500000}, deductions={}, tax_paid={}, other_information={})
        self.assertEqual(result["integration_status"], "sections_integrated")
        self.assertEqual(result["sections"]["salary_schedule"]["gross_salary"], 500000)
        self.assertFalse(result["is_final_return"])
    def test_missing_sections_are_reported(self):
        result = integrate_draft_sections(taxpayer_profile={"pan": "ABCDE1234F"})
        self.assertIn("tax_paid", result["missing_sections"])
        self.assertEqual(result["sections"]["tax_paid"], {})
        self.assertTrue(result["review_required"])
    def test_rejects_invalid_section_type(self):
        with self.assertRaises(TypeError): integrate_draft_sections(salary_schedule=["not", "mapping"])

if __name__ == "__main__": unittest.main()
