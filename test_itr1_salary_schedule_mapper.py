import unittest
from itr1_salary_schedule_mapper import map_salary_schedule

class SalaryMapperTests(unittest.TestCase):
    def test_maps_salary_fields(self):
        result = map_salary_schedule({"basic_salary": 500000, "HRA": 120000, "salary_tds": 25000})
        self.assertEqual(result["fields"]["basic_salary"]["value"], 500000)
        self.assertEqual(result["fields"]["hra"]["value"], 120000)
        self.assertTrue(result["fields"]["salary_tds"]["review_required"])

    def test_missing_values_remain_none(self):
        result = map_salary_schedule({})
        self.assertIsNone(result["fields"]["basic_salary"]["value"])
        self.assertEqual(result["fields"]["basic_salary"]["status"], "missing")

    def test_schedule_is_provisional(self):
        self.assertEqual(map_salary_schedule({})["schedule_status"], "provisional")

if __name__ == "__main__":
    unittest.main()
