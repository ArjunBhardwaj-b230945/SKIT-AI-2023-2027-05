import unittest
from itr1_generation_payload_normalizer import normalize_generation_payload
class Tests(unittest.TestCase):
 def test_aliases(self):
  r=normalize_generation_payload({"assessmentYear":"2027-28","financialYear":"2026-27","taxpayer":{"PAN":"ABCDE1234F"},"financialData":{"grossSalary":10,"tds":2}})
  self.assertEqual(r["assessment_year"],"2027-28"); self.assertEqual(r["taxpayer"]["pan"],"ABCDE1234F"); self.assertEqual(r["financial_data"]["salary_tds"],2)
 def test_no_inference(self):
  r=normalize_generation_payload({"taxpayer":{"name":"Example"}})
  self.assertNotIn("gross_salary",r["financial_data"]); self.assertIsNone(r["assessment_year"])
 def test_type(self):
  with self.assertRaises(TypeError): normalize_generation_payload(None)
if __name__=="__main__": unittest.main()
