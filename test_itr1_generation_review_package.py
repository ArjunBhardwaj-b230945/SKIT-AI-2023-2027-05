import unittest
from itr1_generation_review_package import create_review_package
class Tests(unittest.TestCase):
 def test_review_package(self):
  r=create_review_package({"sections":{"salary_schedule":{"gross_salary":10}}},{"status":"incomplete"},{"review_required":True})
  self.assertEqual(r["draft_status"],"review_required"); self.assertFalse(r["submission_enabled"]); self.assertEqual(r["review_summary"]["validation_status"],"incomplete")
 def test_defaults(self):
  r=create_review_package({"sections":{}}); self.assertTrue(r["review_summary"]["source_review_required"])
 def test_type(self):
  with self.assertRaises(TypeError): create_review_package([])
if __name__=="__main__": unittest.main()
