
import unittest
import uuid
import json
import time
import tempfile
import importlib.util
import types

from pathlib import Path
from unittest.mock import patch, MagicMock

# Replace this import with your actual Python filename.
# from Greenfield Environmental Agency (GEA) import Greenfield Environmental Agency (GEA)
spec = importlib.util.spec_from_file_location(
    "gea",
    "Greenfield Environmental Agency (GEA).py"
)
gea = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gea)

GreenfieldEnvironmentalAgency = gea.GreenfieldEnvironmentalAgency


class TestUUIDValidation(unittest.TestCase):

    def setUp(self):
        self.temp_folder = tempfile.TemporaryDirectory()
        self.validator = types.SimpleNamespace(
            external_uuid_pool=[],
            uuid_api_retry_after=0,
        )
        self.validator.request_external_uuid = types.MethodType(
            GreenfieldEnvironmentalAgency.request_external_uuid,
            self.validator,
        )
        self.validator.get_error_log_folder = lambda: Path(self.temp_folder.name)
        self.validator.save_error_report = types.MethodType(
            GreenfieldEnvironmentalAgency.save_error_report,
            self.validator,
        )

    def tearDown(self):
        self.temp_folder.cleanup()

    # TEST 1: Local UUID must be Version 1.
    def test_local_uuid_version_1(self):

        self.validator.uuid_api_retry_after = time.monotonic() + 30

        result, source = self.validator.request_external_uuid()

        self.assertEqual(uuid.UUID(result).version, 1)
        self.assertEqual(source, "LOCAL FALLBACK")

    # TEST 2: Existing external UUID pool is used.
    def test_external_uuid_pool(self):

        expected_uuid = str(uuid.uuid1())

        self.validator.external_uuid_pool = [expected_uuid]

        result, source = self.validator.request_external_uuid()

        self.assertEqual(result, expected_uuid)
        self.assertEqual(source, "EXTERNAL")
        self.assertEqual(
            len(self.validator.external_uuid_pool), 0
        )

    # TEST 3: External API returns valid UUID Version 1.
    @patch.object(gea.urllib.request, "urlopen")
    def test_external_api_success(self, mock_urlopen):

        generated_uuid = str(uuid.uuid1())

        mock_response = MagicMock()
        mock_response.read.return_value = json.dumps(
            [generated_uuid]
        ).encode("utf-8")

        mock_urlopen.return_value.__enter__.return_value = (
            mock_response
        )

        result, source = self.validator.request_external_uuid()

        self.assertEqual(result, generated_uuid)
        self.assertEqual(source, "EXTERNAL")
        self.assertEqual(uuid.UUID(result).version, 1)

    # TEST 4: Invalid UUID version triggers local fallback.
    @patch.object(gea.urllib.request, "urlopen")
    def test_invalid_external_uuid_fallback(self, mock_urlopen):

        generated_uuid = str(uuid.uuid4())

        mock_response = MagicMock()
        mock_response.read.return_value = json.dumps(
            [generated_uuid]
        ).encode("utf-8")

        mock_urlopen.return_value.__enter__.return_value = (
            mock_response
        )

        result, source = self.validator.request_external_uuid()

        self.assertEqual(uuid.UUID(result).version, 1)
        self.assertEqual(source, "LOCAL FALLBACK")

    # TEST 5: API failure triggers local fallback.
    @patch.object(gea.urllib.request, "urlopen")
    def test_api_failure_fallback(self, mock_urlopen):

        mock_urlopen.side_effect = Exception("API unavailable")

        result, source = self.validator.request_external_uuid()

        self.assertEqual(uuid.UUID(result).version, 1)
        self.assertEqual(source, "LOCAL FALLBACK")
        self.assertGreater(
            self.validator.uuid_api_retry_after,
            time.monotonic()
        )

    # TEST 6: Error report is saved successfully.
    def test_save_error_report(self):

        errors = [
            "Missing sensor_id.",
            "Invalid PM2_5 reading.",
            "Duplicate sensor_id detected."
        ]

        report_path = self.validator.save_error_report(
            "environment_data.csv",
            errors
        )

        self.assertTrue(report_path.exists())
        self.assertEqual(report_path.suffix, ".txt")

        report_content = report_path.read_text(
            encoding="utf-8"
        )

        self.assertIn("GREENFIELD ENVIRONMENTAL AGENCY", report_content)
        self.assertIn("environment_data.csv", report_content)
        self.assertIn("Missing sensor_id.", report_content)
        self.assertIn("Invalid PM2_5 reading.", report_content)
        self.assertIn("Duplicate sensor_id detected.", report_content)

        # Check UUID version in the report filename.
        report_uuid = report_path.stem.split("_errors_")[-1]

        self.assertEqual(uuid.UUID(report_uuid).version, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
