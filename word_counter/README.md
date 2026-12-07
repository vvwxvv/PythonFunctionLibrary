# Word Counter

Counts the words, characters, and lines of the text you enter.

## How it works

1. Run WordCounterApp to open the main window.
2. Paste or type the text you want to count into the text box.
3. Click the count button to see the results.
4. Read the displayed word, character, and line counts.

## Tips

- Clear the text box before entering new content to avoid mixing in old text.
- Results depend on the current text, so click count again after editing.

## Source

- App: WordCounterApp
- Module: WordCounterApp.py

## Dependencies

- PySide6-Essentials>=6.6
- pyinstaller==6.14.2
- pyinstaller-hooks-contrib==2025.5

## Entry

def run(input_dir: str, output_dir: str = "", mark: str = "",
        progress_callback: Optional[Callable[[int], None]] = None) -> str:
    """Split every dream-journal .docx under a folder into wide CSV files.

    Scans ``input_dir`` and all its sub-folders for ``.docx`` journals and
    exports each one to its own CSV (one row per dated entry, columns
    ``date``, ``paragraph[0..n]``, ``mark``, ``createdAt``). The source
    documents are never modified.

    Args:
        input_dir: Folder to scan recursively for ``.docx`` journals.
        output_dir: Folder to write CSVs into. Empty means write each CSV
            next to its source document.
        mark: Free-text tag appended to every row and to the file name.
        progress_callback: Optional callable receiving an integer 0..100
            progress percentage as files are processed.

    Returns:
        A human-readable summary string, e.g.
        ``"Exported 3 of 4 file(s); 1 skipped."``.

    Raises:
        ValueError: If ``input_dir`` is not a string, is empty, or is not an
            existing directory.
        RuntimeError: If no ``.docx`` files are found, if ``python-docx`` is
            missing, or if every discovered file fails to parse or write.
    """
    if not isinstance(input_dir, str) or not input_dir.strip()