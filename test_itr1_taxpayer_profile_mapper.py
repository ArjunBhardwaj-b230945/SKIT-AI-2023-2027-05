import unittest
from itr1_taxpayer_profile_mapper import map_taxpayer_profile

class TaxpayerProfileMapperTests(unittest.TestCase):
    def test_maps_aliases_and_source_names(self):
        result = map_taxpayer_profile({"PAN": "ABCDE1234F", "name": "Example Person"})
        self.assertEqual(result["personal_information"]["pan"], "ABCDE1234F")
        self.assertEqual(result["source_fields"]["pan"], "PAN")
        self.assertEqual(result["personal_information"]["full_name"], "Example Person")
        self.assertTrue(result["review_required"])
    def test_missing_values_remain_none(self):
        result = map_taxpayer_profile({"email": ""})
        self.assertIsNone(result["personal_information"]["pan"])
        self.assertIn("pan", result["missing_fields"])
        self.assertEqual(result["mapping_status"], "incomplete")
    def test_rejects_non_mapping(self):
        with self.assertRaises(TypeError): map_taxpayer_profile([])

if __name__ == "__main__": unittest.main()
