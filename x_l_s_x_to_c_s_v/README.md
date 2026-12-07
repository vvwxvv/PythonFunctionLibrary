# XLSX To CSV

Converts XLSX spreadsheet files into CSV format quickly.

## How it works

1. Click the "Select File" button and choose the XLSX file to convert.
2. Select the worksheet you want to export.
3. Click the "Convert" button to start processing.
4. Choose a save location and export the CSV file.

## Tips

- Only .xlsx files are supported; save older .xls files as .xlsx first.
- After converting, check that Chinese and special characters display correctly in the CSV.

## Source

- App: XLSXToCSVApp
- Module: XLSXToCSVApp.py

## Dependencies

- PySide6-Essentials>=6.6
- pyinstaller==6.14.2
- pyinstaller-hooks-contrib==2025.5

## Entry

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
    if not isinstance(input_path, str) or not input_path.strip()