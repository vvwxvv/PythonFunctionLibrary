# Data Recovery

Recovers deleted files by scanning raw bytes for file signatures (magic numbers).

## How it works

1. Select the disk or partition to scan.
2. Click "Scan" to start searching by file signatures.
3. Wait for the scan to finish and review the list of found files.
4. Check the files you want to recover.
5. Choose a save location and click "Recover" to export the files.

## Tips

- Save recovered files to a different disk to avoid overwriting the data you want to recover.
- Scanning only recognizes known file signatures; files without a signature may not be found.
- Recovery success depends on disk activity, so act as soon as possible.

## Source

- App: DataRecoveryApp
- Module: DataRecoveryApp.py

## Dependencies

- PySide6-Essentials>=6.6
- pyinstaller==6.14.2
- pyinstaller-hooks-contrib==2025.5

## Entry

def run(
    source_path: str,
    output_dir: str,
    file_types: Optional[list] = None,
    offset_start: int = 0,
    offset_end: Optional[int] = None,
    chunk_size: int = 4 * 1024 * 1024,
    max_file_size: int = 512 * 1024 * 1024,
    validate: bool = True,
    progress_callback: Optional[Callable] = None,
) -> str:
    """Carve recoverable files from a raw disk image by scanning for magic-number signatures.

    Args:
        source_path: Path to a disk image or block device to scan.
        output_dir: Destination folder for recovered files; created if missing.
        file_types: Subset of supported types; None means all supported types.
        offset_start: Byte offset to begin scanning (inclusive).
        offset_end: Byte offset to stop scanning (exclusive); None means end of source.
        chunk_size: Read window size in bytes; must be at least 64 KiB.
        max_file_size: Hard cap on any single carved file in bytes.
        validate: Whether to run format-specific validation on each carve.
        progress_callback: Optional callable receiving an integer percent (0..100).

    Returns:
        A human-readable summary string describing the recovery result.

    Raises:
        ValueError: If inputs are invalid (missing source, bad offsets, unknown types,
            empty source, or output path is not a directory).
        RuntimeError: If the source cannot be opened or read, or output cannot be created.
    """
    if not os.path.exists(source_path)