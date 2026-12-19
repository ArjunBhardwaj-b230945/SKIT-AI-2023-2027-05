import unittest
from itr1_field_provenance_tracker import build_field_provenance

class FieldProvenanceTrackerTests(unittest.TestCase):
    def test_verified_and_unverified_sources(self):
        result = build_field_provenance({
            "pan": {"source_document": "Form16", "source_field": "PAN", "source_status": "verified"},
            "salary": {"source_document": "Form16", "source_field": "Gross Salary"}})
        self.assertFalse(result["fields"]["pan"]["review_required"])
        self.assertTrue(result["fields"]["salary"]["review_required"])
        self.assertTrue(result["review_required"])
    def test_empty_provenance(self):
        result = build_field_provenance({})
        self.assertEqual(result["fields"], {})
        self.assertFalse(result["review_required"])
    def test_rejects_invalid_details(self):
        with self.assertRaises(TypeError): build_field_provenance({"pan": "Form16"})

if __name__ == "__main__": unittest.main()
