import unittest
from itr1_generation_input_validator import validate_generation_input
class Tests(unittest.TestCase):
 def test_valid(self):
  r=validate_generation_input({"assessment_year":"2027-28","financial_year":"2026-27","taxpayer":{"pan":"ABCDE1234F"},"financial_data":{"gross_salary":6,"taxable_salary":5,"salary_tds":1}})
  self.assertTrue(r["valid_structure"]); self.assertTrue(r["review_required"])
 def test_missing_values(self):
  r=validate_generation_input({"assessment_year":"2027-28","financial_year":"2026-27","taxpayer":{"pan":"ABCDE1234F"},"financial_data":{"gross_salary":None}})
  self.assertFalse(r["valid_structure"]); self.assertIn("financial_data.salary_tds",[e["field"] for e in r["errors"]])
 def test_type(self):
  with self.assertRaises(TypeError): validate_generation_input([])
if __name__=="__main__": unittest.main()
