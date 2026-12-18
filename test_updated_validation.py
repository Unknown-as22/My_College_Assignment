"""Standalone automated tests for updated_validation.py.

Run: python -m unittest -v test_updated_validation.py
"""
import importlib.util
import unittest
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
VALIDATOR_PATH = BASE_DIR / "updated_validation.py"
spec = importlib.util.spec_from_file_location("gea_validation_under_test", VALIDATOR_PATH)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
Validation = module.Validation
READINGS = module.READING_COLUMNS


def make_csv(identifier="sensor_id", rows=None):
    headers = [identifier, "timestamp", *READINGS]
    if rows is None:
        rows = [["S001", "12:30:45", *(["1.234"] * len(READINGS))]]
    return ",".join(headers) + "\n" + "\n".join(",".join(row) for row in rows)


class FilenameTests(unittest.TestCase):
    def setUp(self): self.validator = Validation()
    def test_valid_filename(self):
        self.assertIn("Valid formatted filename", self.validator.validate_filename("AQ_DATA_20261127140530.csv"))
    def test_prefix_is_case_insensitive(self):
        self.assertIn("Valid formatted filename", self.validator.validate_filename("aq_data_20261127140530.csv"))
    def test_wrong_prefix_rejected(self):
        with self.assertRaisesRegex(ValueError, "Invalid filename format"):
            self.validator.validate_filename("DATA_20261127140530.csv")
    def test_missing_filename_rejected(self):
        with self.assertRaisesRegex(ValueError, "Missing filename"):
            self.validator.validate_filename("")
    def test_wrong_timestamp_length_rejected(self):
        with self.assertRaises(ValueError): self.validator.validate_filename("AQ_DATA_202611271405.csv")
    def test_impossible_date_rejected(self):
        with self.assertRaisesRegex(ValueError, "Invalid filename date/time"):
            self.validator.validate_filename("AQ_DATA_20261340140530.csv")
    def test_impossible_time_rejected(self):
        with self.assertRaisesRegex(ValueError, "Invalid filename date/time"):
            self.validator.validate_filename("AQ_DATA_20261127256030.csv")


class CsvTests(unittest.TestCase):
    def setUp(self): self.validator = Validation()
    def test_valid_sensor_id_csv(self):
        r = self.validator.validate_csv(make_csv())
        self.assertEqual(r["identifier_column"], "sensor_id")
        self.assertEqual(len(r["valid_rows"]), 1)
        self.assertEqual(r["invalid_rows"], [])
    def test_valid_batch_id_csv(self):
        r = self.validator.validate_csv(make_csv("batch_id"))
        self.assertEqual(r["identifier_column"], "batch_id")
        self.assertEqual(len(r["valid_rows"]), 1)
    def test_duplicate_sensor_id_rejected(self):
        row1 = ["S1", "12:30:45", *(["1.234"] * len(READINGS))]
        row2 = ["S1", "12:31:45", *(["2.345"] * len(READINGS))]
        r = self.validator.validate_csv(make_csv("sensor_id", [row1, row2]))
        self.assertEqual(len(r["valid_rows"]), 1)
        self.assertTrue(any("Duplicate sensor_id" in e for e in r["invalid_rows"][0]["errors"]))
    def test_duplicate_batch_id_allowed(self):
        row1 = ["B1", "12:30:45", *(["1.234"] * len(READINGS))]
        row2 = ["B1", "12:31:45", *(["2.345"] * len(READINGS))]
        self.assertEqual(len(self.validator.validate_csv(make_csv("batch_id", [row1, row2]))["valid_rows"]), 2)
    def test_missing_sensor_id_rejected(self):
        row = ["", "12:30:45", *(["1.234"] * len(READINGS))]
        r = self.validator.validate_csv(make_csv("sensor_id", [row]))
        self.assertTrue(any("Missing sensor_id" in e for e in r["invalid_rows"][0]["errors"]))
    def test_missing_reading_rejected(self):
        values = ["1.234"] * len(READINGS); values[0] = ""
        r = self.validator.validate_csv(make_csv("sensor_id", [["S1", "12:30:45", *values]]))
        self.assertTrue(any("Missing value for PM2_5" in e for e in r["invalid_rows"][0]["errors"]))
    def test_non_numeric_reading_rejected(self):
        values = ["1.234"] * len(READINGS); values[2] = "abc"
        r = self.validator.validate_csv(make_csv("sensor_id", [["S1", "12:30:45", *values]]))
        self.assertTrue(any("numeric value required" in e for e in r["invalid_rows"][0]["errors"]))
    def test_nan_and_infinity_rejected(self):
        for bad in ("NaN", "inf", "-inf"):
            values = ["1.234"] * len(READINGS); values[0] = bad
            r = self.validator.validate_csv(make_csv("sensor_id", [["S1", "12:30:45", *values]]))
            self.assertTrue(any("finite number required" in e for e in r["invalid_rows"][0]["errors"]))
    def test_two_decimal_places_rejected(self):
        values = ["1.234"] * len(READINGS); values[0] = "1.23"
        r = self.validator.validate_csv(make_csv("sensor_id", [["S1", "12:30:45", *values]]))
        self.assertTrue(any("exactly 3 decimal places" in e for e in r["invalid_rows"][0]["errors"]))
    def test_four_decimal_places_rejected(self):
        values = ["1.234"] * len(READINGS); values[0] = "1.2345"
        r = self.validator.validate_csv(make_csv("sensor_id", [["S1", "12:30:45", *values]]))
        self.assertTrue(any("exactly 3 decimal places" in e for e in r["invalid_rows"][0]["errors"]))
    def test_negative_three_decimal_value_accepted(self):
        values = ["1.234"] * len(READINGS); values[0] = "-2.125"
        self.assertEqual(len(self.validator.validate_csv(make_csv("sensor_id", [["S1", "12:30:45", *values]]))["valid_rows"]), 1)
    def test_bad_timestamp_format_rejected(self):
        row = ["S1", "12:3:45", *(["1.234"] * len(READINGS))]
        r = self.validator.validate_csv(make_csv("sensor_id", [row]))
        self.assertTrue(any("expected HH:MM:SS" in e for e in r["invalid_rows"][0]["errors"]))
    def test_impossible_timestamp_rejected(self):
        row = ["S1", "25:30:45", *(["1.234"] * len(READINGS))]
        r = self.validator.validate_csv(make_csv("sensor_id", [row]))
        self.assertTrue(any("real HH:MM:SS time" in e for e in r["invalid_rows"][0]["errors"]))
    def test_wrong_header_order_rejected(self):
        headers = ["timestamp", "sensor_id", *READINGS]
        with self.assertRaisesRegex(ValueError, "headers/column order"):
            self.validator.validate_csv(",".join(headers) + "\n")
    def test_missing_header_rejected(self):
        headers = ["sensor_id", "timestamp", *READINGS[:-1]]
        with self.assertRaisesRegex(ValueError, "headers/column order"):
            self.validator.validate_csv(",".join(headers) + "\n")
    def test_duplicate_header_rejected(self):
        headers = ["sensor_id", "timestamp", *READINGS]; headers[-1] = headers[-2]
        with self.assertRaisesRegex(ValueError, "duplicate column names"):
            self.validator.validate_csv(",".join(headers) + "\n")
    def test_empty_content_rejected(self):
        with self.assertRaisesRegex(ValueError, "empty"): self.validator.validate_csv("")
    def test_invalid_utf8_rejected(self):
        with self.assertRaisesRegex(ValueError, "not valid UTF-8"): self.validator.validate_csv(b"\xff\xfe")
    def test_null_byte_rejected(self):
        with self.assertRaisesRegex(ValueError, "null-byte"): self.validator.validate_csv("sensor_id\x00,timestamp")
    def test_malformed_csv_quotes_rejected(self):
        content = ",".join(["sensor_id", "timestamp", *READINGS]) + "\n\"unterminated"
        with self.assertRaisesRegex(ValueError, "Malformed CSV"): self.validator.validate_csv(content)
    def test_short_row_rejected(self):
        content = ",".join(["sensor_id", "timestamp", *READINGS]) + "\nS1,12:30:45,1.234"
        r = self.validator.validate_csv(content)
        self.assertTrue(any("Incorrect number of columns" in e for e in r["invalid_rows"][0]["errors"]))
    def test_long_row_rejected(self):
        r = self.validator.validate_csv(make_csv().rstrip() + ",EXTRA")
        self.assertTrue(any("Incorrect number of columns" in e for e in r["invalid_rows"][0]["errors"]))
    def test_utf8_bom_accepted(self):
        r = self.validator.validate_csv(("\ufeff" + make_csv()).encode("utf-8"))
        self.assertEqual(len(r["valid_rows"]), 1)
    def test_header_only_file_has_zero_rows(self):
        content = ",".join(["sensor_id", "timestamp", *READINGS]) + "\n"
        r = self.validator.validate_csv(content)
        self.assertEqual(r["total_rows"], 0)
        self.assertEqual(r["invalid_rows"], [])

if __name__ == "__main__":
    unittest.main(verbosity=2)
