# File Re Arrange

FileReArrangeApp helps you batch-organize files in a folder by rules.

## How it works

1. Select the folder you want to organize.
2. Set the organizing rules, such as by type or name.
3. Click Run to start organizing.
4. Check the results and confirm where files were moved.

## Tips

- Back up important files before organizing to avoid accidental moves.
- The more specific your rules, the more accurate the results.

## Source

- App: FileReArrangeApp
- Module: FileReArrangeApp.py

## Dependencies

- PySide6-Essentials>=6.6
- pyinstaller==6.14.2
- pyinstaller-hooks-contrib==2025.5

## Entry

def run(
    source_dir: Union[str, Path],
    dest_dir: Union[str, Path],
    formats: List[str],
    recursive: bool = True,
    on_conflict: ConflictStrategy = "rename",
    dry_run: bool = False,
    progress_callback: ProgressCallback = None,
) -> CollectionReport:
    """Collect files of the given formats from a source folder into a destination.

    Walks ``source_dir`` (optionally recursively), selects files whose extension
    matches ``formats``, and copies them into ``dest_dir``. Conflict handling is
    controlled by ``on_conflict``. When ``dry_run`` is True, no files are copied
    but the report records what *would* happen.

    Args:
        source_dir: Directory to scan for matching files.
        dest_dir: Directory into which matching files are copied.
        formats: Non-empty list of extensions (with or without leading dot).
        recursive: If True, descend into subdirectories.
        on_conflict: One of ``"skip"``, ``"overwrite"``, ``"rename"``.
        dry_run: If True, simulate without copying.
        progress_callback: Optional callable receiving 0..100 progress.

    Returns:
        A ``CollectionReport`` describing every file considered.

    Raises:
        ValueError: If inputs are invalid (bad paths, empty formats, bad strategy).
        RuntimeError: If the destination cannot be created or a copy fails.
    """
    # --- validate inputs ---------------------------------------------------
    if not isinstance(formats, (list, tuple)) or not formats:
        raise ValueError("'formats' must be a non-empty list of extensions.")
    if on_conflict not in ("skip", "overwrite", "rename")