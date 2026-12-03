import unittest
from itr1_draft_mapper import map_tax_data_to_itr1

class MapperTests(unittest.TestCase):
    def test_maps_fields_and_review_status(self):
        data = {"form16":{"fields":{"pan":{"value":"ABCDE1234F","status":"verified","source":"Form16:p1"},"assessment_year":{"value":"2026-27","status":"verified"},"salary_tds":{"value":25000,"status":"review_required"}}}}
        result = map_tax_data_to_itr1(data)
        self.assertEqual(result["mapped_fields"]["personal_information.pan"]["value"], "ABCDE1234F")
        self.assertIn("salary_tds", result["fields_requiring_review"])
    def test_missing_remains_none(self):
        result = map_tax_data_to_itr1({"form16":{"fields":{"pan":None}}})
        self.assertIsNone(result["mapped_fields"]["personal_information.pan"]["value"])
        self.assertIn("pan", result["missing_fields"])
    def test_no_tax_calculation_or_filing(self):
        result = map_tax_data_to_itr1({"form16":{"fields":{}}})
        self.assertFalse(result["tax_calculation_performed"])
        self.assertFalse(result["filing_performed"])

if __name__ == "__main__": unittest.main()
