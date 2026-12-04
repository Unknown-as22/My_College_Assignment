"""Strategy-based validation for Greenfield Environmental Agency CSV files.

The Validation class is the context: it selects and runs the strategies needed
for filename, header, row structure, identifier, timestamp and reading checks.
"""

import csv
import difflib
import io
import math
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import PurePosixPath


# ---------------------------------------------------------------------------
# Shared validation settings
# ---------------------------------------------------------------------------

VALID_PREFIX = "AQ_DATA_"
FILENAME_TIMESTAMP_FORMAT = "%Y%m%d%H%M%S"
ROW_TIMESTAMP_FORMAT = "%H:%M:%S"

READING_COLUMNS = [
    "PM2_5", "PM10", "NO2", "O3", "CO",
    "temperature", "humidity", "SO2", "NH3", "VOC",
]

EXPECTED_HEADERS = ["batch_id", "timestamp", *READING_COLUMNS]
SENSOR_ID_HEADERS = ["sensor_id", "timestamp", *READING_COLUMNS]
HEADER_SCHEMAS = {
    "batch_id": EXPECTED_HEADERS,
    "sensor_id": SENSOR_ID_HEADERS,
}

# Every reading must contain a decimal point followed by exactly three digits.
# Examples accepted: 4.765, 0.040, -2.125
THREE_DECIMAL_PATTERN = re.compile(r"^[+-]?\d+\.\d{3}$")


# ---------------------------------------------------------------------------
# Strategy pattern: common strategy interface
# ---------------------------------------------------------------------------

class ValidationStrategy(ABC):
    """Interface shared by all validation strategies."""

    @abstractmethod
    def validate(self, context):
        """Validate the supplied context, returning a result or adding errors."""
        raise NotImplementedError


class FilenameValidationStrategy(ValidationStrategy):
    """Check the AQ_DATA_ filename prefix and 14-digit date/time suffix."""

    def validate(self, filename):
        if not filename:
            raise ValueError("Missing filename.")

        filepath = PurePosixPath(str(filename).replace("\\", "/"))
        file_name = filepath.stem
        match = re.fullmatch(
            rf"{re.escape(VALID_PREFIX)}(\d{{14}})",
            file_name,
            flags=re.IGNORECASE,
        )
        if not match:
            raise ValueError(
                "Invalid filename format. Expected "
                "AQ_DATA_YYYYMMDDHHMMSS (for example, "
                "AQ_DATA_20261127140530)."
            )

        try:
            datetime.strptime(match.group(1), FILENAME_TIMESTAMP_FORMAT)
        except ValueError:
            raise ValueError(
                "Invalid filename date/time. The 14 digits after AQ_DATA_ "
                "must form a real date and time in YYYYMMDDHHMMSS format."
            ) from None

        return (
            "Valid formatted filename: AQ_DATA_ prefix and valid "
            "YYYYMMDDHHMMSS timestamp."
        )


class HeaderValidationStrategy(ValidationStrategy):
    """Check that all required headers exist in the required order."""

    @staticmethod
    def choose_identifier_column(headers):
        normalised = [header.strip().lower() for header in headers]
        first_header = normalised[0] if normalised else ""
        closest = difflib.get_close_matches(
            first_header, ["sensor_id", "batch_id"], n=1, cutoff=0.55
        )
        if closest:
            return closest[0]
        if any(header.startswith("sensor") for header in normalised):
            return "sensor_id"
        if any(header.startswith("batch") for header in normalised):
            return "batch_id"
        return "batch_id"

    def validate(self, headers):
        if not headers or all(not header for header in headers):
            raise ValueError("Missing CSV headers: the header row is empty.")

        if len(headers) != len(set(headers)):
            raise ValueError(
                "Incorrect CSV headers: duplicate column names were found."
            )

        identifier_column = self.choose_identifier_column(headers)
        expected_headers = HEADER_SCHEMAS[identifier_column]

        if headers != expected_headers:
            missing = [name for name in expected_headers if name not in headers]
            unexpected = [name for name in headers if name not in expected_headers]
            details = (
                "Incorrect or missing CSV headers/column order. "
                f"Expected: {', '.join(expected_headers)}. "
                f"Missing: {', '.join(missing) if missing else 'None'}. "
                f"Unexpected: {', '.join(unexpected) if unexpected else 'None'}."
            )
            if identifier_column == "sensor_id" and "sensor" in headers:
                details += " Use the exact header 'sensor_id', not 'sensor'."
            raise ValueError(details)

        return identifier_column, expected_headers


@dataclass
class RowValidationContext:
    """Data shared by all row-level validation strategies."""

    row_number: int
    raw_row: list
    identifier_column: str
    expected_column_count: int
    seen_sensor_ids: set
    row: list = field(default_factory=list)
    errors: list = field(default_factory=list)

    def __post_init__(self):
        self.row = [str(value).strip() for value in self.raw_row]


class ColumnCountValidationStrategy(ValidationStrategy):
    """Check row width and normalise it so later checks remain safe."""

    def validate(self, context):
        actual_count = len(context.row)
        if actual_count != context.expected_column_count:
            context.errors.append(
                f"Incorrect number of columns: expected "
                f"{context.expected_column_count}, found {actual_count}."
            )

        if actual_count < context.expected_column_count:
            context.row.extend([""] * (context.expected_column_count - actual_count))
        elif actual_count > context.expected_column_count:
            context.row = context.row[:context.expected_column_count]


class IdentifierValidationStrategy(ValidationStrategy):
    """Check identifier presence and enforce uniqueness for sensor_id only."""

    def validate(self, context):
        identifier = context.row[0]
        if not identifier:
            context.errors.append(f"Missing {context.identifier_column}.")
        elif context.identifier_column == "sensor_id":
            if identifier in context.seen_sensor_ids:
                context.errors.append(
                    f"Duplicate sensor_id value '{identifier}' within this file."
                )
            else:
                context.seen_sensor_ids.add(identifier)
        # Repeated batch_id values are intentionally allowed.


class TimestampValidationStrategy(ValidationStrategy):
    """Check that the timestamp is a real HH:MM:SS time."""

    def validate(self, context):
        timestamp = context.row[1]
        if not re.fullmatch(r"\d{2}:\d{2}:\d{2}", timestamp):
            context.errors.append(
                f"Invalid timestamp '{timestamp}'; expected HH:MM:SS."
            )
            return

        try:
            datetime.strptime(timestamp, ROW_TIMESTAMP_FORMAT)
        except ValueError:
            context.errors.append(
                f"Invalid timestamp '{timestamp}'; expected a real HH:MM:SS time."
            )


class ReadingValidationStrategy(ValidationStrategy):
    """Check that all ten readings are finite numbers with exactly 3 decimals."""

    def validate(self, context):
        for index, column_name in enumerate(READING_COLUMNS, start=2):
            value = context.row[index]

            if not value:
                context.errors.append(f"Missing value for {column_name}.")
                continue

            try:
                number = float(value)
            except ValueError:
                context.errors.append(
                    f"Invalid {column_name} reading '{value}': numeric value required."
                )
                continue

            if not math.isfinite(number):
                context.errors.append(
                    f"Invalid {column_name} reading '{value}': finite number required."
                )
                continue

            if not THREE_DECIMAL_PATTERN.fullmatch(value):
                context.errors.append(
                    f"Invalid {column_name} format '{value}': "
                    "exactly 3 decimal places required (example: 4.765)."
                )


# ---------------------------------------------------------------------------
# Context class: public interface used by the Tkinter application
# ---------------------------------------------------------------------------

class Validation:
    """Select and run validation strategies for filenames and CSV files."""

    VALID_PREFIX = VALID_PREFIX
    FILENAME_TIMESTAMP_FORMAT = FILENAME_TIMESTAMP_FORMAT
    ROW_TIMESTAMP_FORMAT = ROW_TIMESTAMP_FORMAT
    READING_COLUMNS = READING_COLUMNS
    EXPECTED_HEADERS = EXPECTED_HEADERS
    SENSOR_ID_HEADERS = SENSOR_ID_HEADERS
    HEADER_SCHEMAS = HEADER_SCHEMAS

    def __init__(self):
        self.filename_strategy = FilenameValidationStrategy()
        self.header_strategy = HeaderValidationStrategy()
        self.row_strategies = [
            ColumnCountValidationStrategy(),
            IdentifierValidationStrategy(),
            TimestampValidationStrategy(),
            ReadingValidationStrategy(),
        ]

    @staticmethod
    def _decode_content(content):
        """Decode CSV bytes while allowing a UTF-8 byte-order mark."""
        if content is None or content == b"" or content == "":
            raise ValueError("The CSV file is empty (0 bytes).")

        if isinstance(content, bytes):
            try:
                return content.decode("utf-8-sig")
            except UnicodeDecodeError:
                raise ValueError(
                    "Malformed CSV file: content is not valid UTF-8 text."
                ) from None

        if isinstance(content, str):
            return content

        raise ValueError(
            "Malformed CSV file: expected file content as bytes or text."
        )

    def validate_filename(self, filename):
        """Run the filename validation strategy."""
        return self.filename_strategy.validate(filename)

    def validate_csv(self, content):
        """Run header and row strategies; return a complete validation report.

        File-level problems (empty file, encoding, malformed CSV or headers)
        raise ValueError. Row-level problems are collected for the GUI logs.
        """
        text = self._decode_content(content)
        if "\x00" in text:
            raise ValueError(
                "Malformed CSV file: null-byte characters were found in the content."
            )

        try:
            reader = csv.reader(io.StringIO(text, newline=""), strict=True)
            rows = list(reader)
        except (csv.Error, UnicodeError) as error:
            raise ValueError(f"Malformed CSV file: {error}") from None

        if not rows:
            raise ValueError("Malformed CSV file: no header row was found.")

        headers = [header.strip() for header in rows[0]]
        identifier_column, expected_headers = self.header_strategy.validate(headers)

        valid_rows = []
        invalid_rows = []
        seen_sensor_ids = set()
        expected_column_count = len(expected_headers)

        for row_number, raw_row in enumerate(rows[1:], start=2):
            context = RowValidationContext(
                row_number=row_number,
                raw_row=raw_row,
                identifier_column=identifier_column,
                expected_column_count=expected_column_count,
                seen_sensor_ids=seen_sensor_ids,
            )

            for strategy in self.row_strategies:
                strategy.validate(context)

            row_result = {
                "row_number": row_number,
                "identifier_column": identifier_column,
                "identifier": context.row[0] or "(missing)",
            }

            if context.errors:
                row_result["errors"] = context.errors
                invalid_rows.append(row_result)
            else:
                identifier_status = (
                    "non-empty, unique sensor_id"
                    if identifier_column == "sensor_id"
                    else "non-empty batch_id (duplicate batch_id values are allowed)"
                )
                row_result["message"] = (
                    f"Valid row: correct column count, {identifier_status}, "
                    "valid timestamp, and all ten readings have exactly "
                    "three decimal places."
                )
                valid_rows.append(row_result)

        return {
            "total_rows": len(rows) - 1,
            "identifier_column": identifier_column,
            "headers": headers,
            "valid_rows": valid_rows,
            "invalid_rows": invalid_rows,
        }
