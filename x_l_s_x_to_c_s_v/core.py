import os
from pathlib import Path
from typing import Callable, List, Optional, Tuple

import pandas as pd

ProgressCallback = Optional[Callable[[int], None]]

_EXCEL_SUFFIXES = frozenset({".xlsx", ".xls"})


def _convert_single_file(
    input_path: Path,
    output_path: Path,
    encoding: str,
    overwrite: bool,
) -> List[Tuple[str, int, int]]:
    """Convert one Excel workbook to one or more CSV files.

    Args:
        input_path: Existing Excel file to read.
        output_path: Target CSV path (used as base when multiple sheets exist).
        encoding: Encoding used when writing CSV files.
        overwrite: When ``False``, refuse to overwrite existing CSV files.

    Returns:
        List of (output_path, rows, cols) tuples for each written CSV.

    Raises:
        ValueError: If an output file exists and ``overwrite`` is ``False``.
        RuntimeError: If pandas cannot read the workbook or write the CSV.
    """
    try:
        with pd.ExcelFile(input_path) as excel_file:
            sheet_names = list(excel_file.sheet_names)
    except Exception as exc:  # noqa: BLE001 - surface as RuntimeError
        raise RuntimeError(
            f"Failed to open Excel file '{input_path}': {exc}"
        ) from exc

    if not sheet_names:
        raise RuntimeError(f"Excel file '{input_path}' contains no sheets.")

    exported: List[Tuple[str, int, int]] = []

    if len(sheet_names) == 1:
        targets = [(sheet_names[0], output_path)]
    else:
        base = output_path.with_suffix("")
        targets = [
            (sheet, Path(f"{base}_{sheet}.csv")) for sheet in sheet_names
        ]

    for sheet, sheet_out in targets:
        if sheet_out.exists() and not overwrite:
            raise ValueError(
                f"Output file already exists: '{sheet_out}'. "
                f"Enable overwrite to replace it."
            )
        try:
            df = pd.read_excel(input_path, sheet_name=sheet)
            df.to_csv(sheet_out, index=False, encoding=encoding)
        except Exception as exc:  # noqa: BLE001 - surface as RuntimeError
            raise RuntimeError(
                f"Failed to convert sheet '{sheet}' of '{input_path}' "
                f"to '{sheet_out}': {exc}"
            ) from exc
        exported.append((str(sheet_out), len(df), len(df.columns)))

    return exported


def run(
    input_path: str,
    output_path: Optional[str] = None,
    output_dir: Optional[str] = None,
    prefix: str = "",
    encoding: str = "utf-8-sig",
    overwrite: bool = False,
    progress_callback: ProgressCallback = None,
) -> List[Tuple[str, int, int]]:
    """Convert Excel file(s) to CSV, handling a single file or a whole folder.

    If ``input_path`` is a file, it is converted directly (multi-sheet
    workbooks produce one CSV per sheet). If it is a folder, every
    ``.xlsx`` / ``.xls`` file inside it is converted.

    Args:
        input_path: Path to an Excel file or a folder containing Excel files.
        output_path: Target CSV path for single-file mode. Defaults to the
            input file's name with a ``.csv`` suffix.
        output_dir: Destination folder for folder mode. Defaults to the
            source folder.
        prefix: Optional filename prefix applied to every output CSV in
            folder mode.
        encoding: CSV encoding; ``utf-8-sig`` is Excel-safe by default.
        overwrite: When ``False``, refuse to overwrite existing CSV files.
        progress_callback: Optional callable receiving an integer 0..100
            progress percentage.

    Returns:
        List of (output_path, rows, cols) tuples for every written CSV.

    Raises:
        ValueError: If ``input_path`` is missing, the wrong type, not an
            Excel file, or an output file exists while ``overwrite`` is
            ``False``.
        RuntimeError: If pandas cannot read a workbook or write a CSV.
    """
    if not isinstance(input_path, str) or not input_path.strip():
        raise ValueError("'input_path' must be a non-empty string.")

    source = Path(input_path).expanduser()
    if not source.exists():
        raise ValueError(f"Input path does not exist: '{input_path}'")

    if progress_callback:
        progress_callback(0)

    exported: List[Tuple[str, int, int]] = []

    if source.is_file():
        if source.suffix.lower() not in _EXCEL_SUFFIXES:
            raise ValueError(
                f"Not an Excel file (expected .xlsx/.xls): '{input_path}'"
            )
        if output_path is not None:
            target = Path(output_path).expanduser()
        else:
            target = source.with_suffix(".csv")
        if target.parent and not target.parent.exists():
            target.parent.mkdir(parents=True, exist_ok=True)

        if progress_callback:
            progress_callback(30)

        exported = _convert_single_file(source, target, encoding, overwrite)

        if progress_callback:
            progress_callback(100)
        return exported

    if not source.is_dir():
        raise ValueError(f"Input path is neither a file nor a folder: '{input_path}'")

    excel_files = sorted(
        p for p in source.iterdir()
        if p.is_file() and p.suffix.lower() in _EXCEL_SUFFIXES
    )
    if not excel_files:
        raise ValueError(f"No Excel files found in folder: '{input_path}'")

    dest = Path(output_dir).expanduser() if output_dir else source
    dest.mkdir(parents=True, exist_ok=True)

    total = len(excel_files)
    for index, excel_file in enumerate(excel_files, start=1):
        base_name = excel_file.stem
        target = dest / f"{prefix}{base_name}.csv"
        exported.extend(
            _convert_single_file(excel_file, target, encoding, overwrite)
        )
        if progress_callback:
            progress_callback(int(index * 100 / total))

    if progress_callback:
        progress_callback(100)

    return exported
