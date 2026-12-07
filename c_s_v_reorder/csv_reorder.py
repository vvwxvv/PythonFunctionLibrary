"""
CSV Reorder Utility – Production-ready implementation
Works identically in source and PyInstaller builds.
"""

import csv
import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union
from dataclasses import dataclass, field


@dataclass
class SortColumn:
    """Column to sort by."""
    name: str
    is_date: bool = False

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("Column name must be a non-empty string")
        self.name = self.name.strip()


@dataclass
class CSVReorderConfig:
    """Configuration for reordering."""
    sort_columns: List[SortColumn]
    reverse: bool = False
    use_language_sorting: bool = False
    language_column: str = "language"
    language_order: List[str] = field(default_factory=lambda: ["EN", "CN"])
    output_prefix: str = "sorted_"
    encoding: str = "utf-8"

    def __post_init__(self):
        if not self.sort_columns:
            raise ValueError("At least one sort column must be specified")
        if self.use_language_sorting and not self.language_column.strip():
            raise ValueError("Language column name cannot be empty when language sorting is enabled")
        if self.use_language_sorting and not self.language_order:
            raise ValueError("Language order cannot be empty when language sorting is enabled")


class CSVReorderError(Exception):
    """Raised for any reorder-related error."""
    pass


class CSVReorder:
    """
    Robust CSV re-ordering utility.
    Supports multi-column sorting, date parsing, language ordering,
    comprehensive logging, and works frozen with PyInstaller.
    """

    DATE_FORMATS = [
        "%Y-%m-%d", "%Y/%m/%d", "%d-%m-%Y", "%d/%m/%Y", "%Y",
        "%Y-%m", "%m-%Y", "%m/%d/%Y", "%d.%m.%Y", "%Y.%m.%d",
    ]

    def __init__(self, config: CSVReorderConfig, logger: Optional[logging.Logger] = None):
        self.config = config
        self.logger = logger or self._setup_default_logger()
        self._validate_config()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _setup_default_logger(self) -> logging.Logger:
        logger = logging.getLogger(__name__)
        logger.setLevel(logging.INFO)
        if not logger.handlers:
            handler = logging.StreamHandler(sys.stdout)
            handler.setFormatter(logging.Formatter(
                "%(asctime)s - %(name)s - %(levelname)s - %(message)s"))
            logger.addHandler(handler)
        return logger

    def _validate_config(self) -> None:
        try:
            for col in self.config.sort_columns:
                if not isinstance(col, SortColumn):
                    raise ValueError(f"Invalid sort column type: {type(col)}")
            "test".encode(self.config.encoding)
        except Exception as e:
            raise CSVReorderError(f"Configuration validation failed: {e}")

    def parse_date(self, date_string: str) -> Union[datetime, str]:
        if not isinstance(date_string, str) or not date_string.strip():
            return date_string
        date_string = date_string.strip()
        for fmt in self.DATE_FORMATS:
            try:
                return datetime.strptime(date_string, fmt)
            except ValueError:
                continue
        self.logger.warning(f"Could not parse date: '{date_string}'")
        return date_string

    def _validate_csv_columns(self, fieldnames: List[str]) -> None:
        if not fieldnames:
            raise CSVReorderError("CSV file has no columns")

        sort_names = {col.name for col in self.config.sort_columns}
        missing = sort_names - set(fieldnames)
        if missing:
            # Log what was actually found to make debugging easy
            self.logger.error(f"Available columns ({len(fieldnames)}): {fieldnames}")
            self.logger.error(f"Requested sort columns: {sorted(sort_names)}")
            raise CSVReorderError(f"Sort columns missing: {', '.join(missing)}")

        if (self.config.use_language_sorting and
                self.config.language_column not in fieldnames):
            raise CSVReorderError(f"Language column '{self.config.language_column}' missing")

    def _create_sort_key(self, row: Dict[str, Any]) -> Tuple:
        try:
            key_parts = []
            if self.config.use_language_sorting:
                lang = row.get(self.config.language_column, "").strip()
                try:
                    idx = self.config.language_order.index(lang)
                except ValueError:
                    idx = len(self.config.language_order)
                key_parts.append(idx)

            for col in self.config.sort_columns:
                val = row.get(col.name, "")
                if col.is_date and val:
                    key_parts.append(self.parse_date(str(val)))
                else:
                    key_parts.append(str(val).lower() if val else "")
            return tuple(key_parts)
        except Exception as e:
            raise CSVReorderError(f"Error creating sort key: {e}")

    # ------------------------------------------------------------------
    # FIX 1 – Robust delimiter detection extracted to its own method.
    #
    # Problems with the original approach:
    #   • No `delimiters` constraint → sniffer considered ANY character,
    #     including '-' (from date strings), '/' (from URLs), etc.
    #   • Only 2 048 bytes sampled – too small when the first data row
    #     alone contains thousands of bytes of Chinese text.
    #   • No sanity-check: if the detected delimiter yields only 1 column,
    #     the result is silently wrong.
    # ------------------------------------------------------------------
    def _detect_delimiter(self, file_path: Path) -> str:
        """
        Detect the CSV delimiter from file content.
        Returns ',' as a safe fallback whenever detection is unreliable.
        """
        try:
            with open(file_path, "rb") as fb:
                # Read more bytes so the header row is always fully included
                raw = fb.read(16384)
            if not raw:
                return ","

            sample = raw.decode("utf-8", "ignore")

            # Restrict candidates to common delimiters only.
            # Without this, csv.Sniffer may pick '-', '/', '_', or any
            # other character that appears frequently in your data.
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            detected = dialect.delimiter

            # Sanity-check: split the first non-empty line by the detected
            # delimiter and confirm we get more than one column.
            first_line = next(
                (ln.lstrip("\ufeff") for ln in sample.splitlines() if ln.strip()),
                ""
            )
            if len(first_line.split(detected)) <= 1:
                self.logger.warning(
                    f"Detected delimiter {detected!r} yields only 1 column on "
                    f"the header line – falling back to ','"
                )
                return ","

            self.logger.info(f"Detected CSV delimiter: {detected!r}")
            return detected

        except csv.Error:
            self.logger.warning("Delimiter sniffing failed – defaulting to ','")
            return ","
        except Exception as e:
            self.logger.warning(f"Delimiter detection error ({e}) – defaulting to ','")
            return ","

    # ------------------------------------------------------------------
    # FIX 2 – Clean field names and remap row keys.
    #
    # Problems with the original approach:
    #   • BOM (\ufeff) prepended by some editors (e.g. Excel "Save as UTF-8")
    #     sticks to the first field name, making it '\ufeff_id' not '_id'.
    #   • Leading/trailing spaces in field names cause silent mismatches.
    #   • Row dict keys kept the raw (possibly dirty) names even after
    #     the fieldnames list was cleaned, so subsequent lookups failed.
    # ------------------------------------------------------------------
    def _read_csv_file(self, file_path: Path) -> Tuple[List[str], List[Dict[str, Any]]]:
        try:
            delimiter = self._detect_delimiter(file_path)

            # 'utf-8-sig' transparently strips a UTF-8 BOM when present,
            # which is the safest choice for files that may come from Windows
            # tools or Excel exports.
            encoding = self.config.encoding
            if encoding.lower().replace("-", "").replace("_", "") in ("utf8",):
                encoding = "utf-8-sig"

            with open(file_path, "r", newline="", encoding=encoding) as f:
                reader = csv.DictReader(f, delimiter=delimiter)
                raw_fieldnames = reader.fieldnames
                if not raw_fieldnames:
                    raise CSVReorderError("CSV file has no header row")

                # Strip BOM artifact and surrounding whitespace from every
                # field name so column lookups are reliable.
                fieldnames: List[str] = [
                    fn.strip().lstrip("\ufeff").strip()
                    for fn in raw_fieldnames
                ]

                self.logger.info(f"Parsed {len(fieldnames)} columns: {fieldnames}")

                # Map original (potentially dirty) key → cleaned key so that
                # the row dicts we return use the same names as `fieldnames`.
                key_map: Dict[str, str] = {
                    orig: clean
                    for orig, clean in zip(raw_fieldnames, fieldnames)
                }

                data: List[Dict[str, Any]] = []
                for row in reader:
                    cleaned_row = {
                        key_map.get(k, k.strip().lstrip("\ufeff").strip()): v
                        for k, v in row.items()
                        if k is not None          # DictReader may yield None for extra fields
                    }
                    data.append(cleaned_row)

            self.logger.info(f"Successfully read {len(data)} rows from {file_path}")
            return fieldnames, data

        except UnicodeDecodeError as e:
            raise CSVReorderError(f"Encoding error reading CSV file: {e}")
        except csv.Error as e:
            raise CSVReorderError(f"CSV parsing error: {e}")
        except CSVReorderError:
            raise
        except Exception as e:
            raise CSVReorderError(f"Error reading CSV file: {e}")

    # ------------------------------------------------------------------
    # Write file
    # ------------------------------------------------------------------
    def _write_csv_file(self, file_path: Path, fieldnames: List[str],
                        data: List[Dict[str, Any]]) -> None:
        try:
            file_path.parent.mkdir(parents=True, exist_ok=True)
            with open(file_path, "w", newline="", encoding=self.config.encoding) as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(data)
            self.logger.info(f"Successfully wrote {len(data)} rows to {file_path}")
        except Exception as e:
            raise CSVReorderError(f"Error writing CSV file: {e}")

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def reorder_csv(self, input_file: Union[str, Path],
                    output_directory: Union[str, Path]) -> Optional[Path]:
        try:
            input_path = Path(input_file)
            output_dir = Path(output_directory)

            self.logger.info(f"Starting CSV reordering: {input_path}")

            if not input_path.exists() or not input_path.is_file():
                raise CSVReorderError(f"Input file not found: {input_path}")

            fieldnames, data = self._read_csv_file(input_path)
            if not data:
                raise CSVReorderError("The input CSV file contains no data rows")

            self._validate_csv_columns(fieldnames)

            self.logger.info("Sorting CSV data...")
            sorted_data = sorted(data, key=self._create_sort_key,
                                 reverse=self.config.reverse)

            output_path = output_dir / f"{self.config.output_prefix}{input_path.name}"
            self._write_csv_file(output_path, fieldnames, sorted_data)

            self.logger.info(f"CSV reordering completed successfully: {output_path}")
            return output_path

        except CSVReorderError:
            raise
        except Exception as e:
            error_msg = f"Unexpected error during CSV reordering: {e}"
            self.logger.error(error_msg)
            raise CSVReorderError(error_msg)

    def reorder_csv_safe(self, input_file: Union[str, Path],
                         output_directory: Union[str, Path]) -> Optional[Path]:
        try:
            return self.reorder_csv(input_file, output_directory)
        except CSVReorderError as e:
            self.logger.error(f"CSV reordering failed: {e}")
            return None
        except Exception as e:
            self.logger.error(f"Unexpected error: {e}")
            return None


# ------------------------------------------------------------------
# Convenience factory
# ------------------------------------------------------------------
def create_reorder_config(sort_columns: List[Tuple[str, bool]], **kwargs) -> CSVReorderConfig:
    cols = [SortColumn(name=n, is_date=d) for n, d in sort_columns]
    return CSVReorderConfig(sort_columns=cols, **kwargs)


# ------------------------------------------------------------------
# Quick CLI smoke-test
# ------------------------------------------------------------------
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    cfg = create_reorder_config([("year", True), ("title", False)])
    ro = CSVReorder(cfg)
    ro.reorder_csv_safe("sample.csv", "sorted_output")
