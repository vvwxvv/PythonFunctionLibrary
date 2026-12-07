#!/usr/bin/env python3
"""
main.py — CSV Reorder shell.

Pick a CSV, type the column(s) to sort by, hit Start Sorting. A new
file is written next to the original (or into the chosen output
folder) with the "sorted_" prefix — the source file is never touched.

    exhibitions.csv   ->   sorted_exhibitions.csv

Column fields accept comma-separated names, in priority order:

    Sort Columns   year, title      first by year, then by title
    Date Columns   year             parse "year" with the date formats
                                    in CSVReorder.DATE_FORMATS instead
                                    of sorting it as plain text

Group by Language reveals two more fields (language column name and
the order its values should appear in), so bilingual rows cluster
EN-first, CN-second before the normal sort keys apply.

Everything else is fixed below: output prefix and encoding. Delimiter,
BOM stripping, and header cleaning are handled inside
assets/csv_reorder.py, so Excel-exported UTF-8 files and semicolon /
tab files all work without extra UI controls.
"""

import logging
import sys
import traceback
from pathlib import Path

from src.assets.csv_reorder import (
    CSVReorder,
    CSVReorderError,
    create_reorder_config,
)

# ---- fixed defaults (not exposed in the UI) ------------------------------
DEFAULTS = dict(
    output_prefix="sorted_",   # written as sorted_<original name>.csv
    encoding="utf-8",          # reader upgrades this to utf-8-sig itself
    fallback_language_order=["EN", "CN"],
)


def resolve_config(relative_path: str) -> str:
    """
    Safely resolve paths whether running in VS Code or as a PyInstaller .exe
    """
    if hasattr(sys, "_MEIPASS"):
        # PyInstaller extracts files to a temporary _MEIPASS folder
        base_path = Path(sys._MEIPASS)
    else:
        # Running normally via python main.py
        base_path = Path(__file__).parent

    return str(base_path / relative_path)


def _split_names(raw) -> list:
    """
    Split a user-typed list of column names. Tolerates full-width commas
    and enumeration commas so a bilingual keyboard doesn't break input.
    """
    if not raw:
        return []
    text = (str(raw)
            .replace("\uff0c", ",")   # ，
            .replace("\u3001", ",")   # 、
            .replace(";", ","))
    return [part.strip() for part in text.split(",") if part.strip()]


class _CallbackHandler(logging.Handler):
    """Forward CSVReorder's log records to the shell's log_callback."""

    def __init__(self, callback) -> None:
        super().__init__(level=logging.INFO)
        self._callback = callback

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._callback(record.getMessage())
        except Exception:  # noqa: BLE001 — logging must never break the run
            pass


def _build_logger(log_callback=None) -> logging.Logger:
    logger = logging.getLogger("csv_reorder_ui")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
    stream = logging.StreamHandler(sys.stdout)
    stream.setFormatter(logging.Formatter("%(levelname)s - %(message)s"))
    logger.addHandler(stream)
    if log_callback:
        logger.addHandler(_CallbackHandler(log_callback))
    return logger


def reorder_task(input_file: str,
                 sort_columns: str,
                 date_columns: str = "",
                 reverse: bool = False,
                 use_language_sorting: bool = False,
                 language_column: str = "language",
                 language_order: str = "EN, CN",
                 output_dir: str = "",
                 progress_callback=None,
                 log_callback=None) -> str:
    # language_column / language_order carry defaults because the shell
    # drops hidden rows from kwargs when the toggle is off.
    source = Path(input_file)
    if not source.is_file():
        return f"'{source}' is not a valid CSV file."

    names = _split_names(sort_columns)
    if not names:
        return "Type at least one column name in Sort Columns."

    date_names = {n.lower() for n in _split_names(date_columns)}
    column_spec = [(name, name.lower() in date_names) for name in names]

    unknown_dates = date_names - {n.lower() for n in names}
    output_root = Path(output_dir) if output_dir else source.parent

    logger = _build_logger(log_callback)
    if progress_callback:
        progress_callback(10)

    try:
        config = create_reorder_config(
            column_spec,
            reverse=bool(reverse),
            use_language_sorting=bool(use_language_sorting),
            language_column=(language_column or "language").strip(),
            language_order=(_split_names(language_order)
                            or DEFAULTS["fallback_language_order"]),
            output_prefix=DEFAULTS["output_prefix"],
            encoding=DEFAULTS["encoding"],
        )
        if progress_callback:
            progress_callback(30)

        output_path = CSVReorder(config, logger=logger).reorder_csv(
            source, output_root)
    except CSVReorderError as exc:
        return f"Could not sort this file.\n\n{exc}"
    except Exception as exc:  # noqa: BLE001
        logger.error("Unexpected failure: %s", exc)
        return f"Unexpected error.\n\n{exc}"

    if progress_callback:
        progress_callback(100)

    # ============================================================
    # 修改点：明确显示输入文件名和输出文件名，消除“读 demo”的误解
    # ============================================================
    order = "descending" if reverse else "ascending"
    result = (
        f"Input file:  {source.name}\n"
        f"Output file: {output_path.name}\n"
        f"Sorted by {', '.join(names)} ({order})."
    )
    if use_language_sorting:
        result += f"\nGrouped by '{config.language_column}': " \
                  f"{' > '.join(config.language_order)}"
    if unknown_dates:
        result += ("\nIgnored date column(s) not in the sort list: "
                   + ", ".join(sorted(unknown_dates)))
    result += f"\n\nSaved to: {output_path}"
    return result


