# Ico To Icns

Converts ICO icon files into the ICNS format used by macOS.

## How it works

1. Click the "Select File" button and choose the ICO file to convert.
2. Choose the output location where the generated ICNS file will be saved.
3. Click the "Convert" button to start the conversion.
4. Wait for the completion message, then open the output location to find the ICNS file.

## Tips

- Only ICO input is supported; convert other formats first.
- The resulting ICNS size depends on the image sizes contained in the original ICO.

## Source

- App: IcoToIcnsApp
- Module: IcoToIcnsApp.py

## Dependencies

- PySide6-Essentials>=6.6
- pyinstaller==6.14.2
- pyinstaller-hooks-contrib==2025.5

## Entry

def run(
    folder_path: str,
    progress_callback: Optional[Callable[[int], None]] = None,
) -> List[str]:
    """Convert every .ico file under a folder (recursively) to .icns.

    Existing .icns files are skipped (overwrite protection). Original .ico
    files are preserved. Each result line is prefixed with [OK], [SKIP], or
    [FAIL] and contains the path relative to ``folder_path``.

    Args:
        folder_path: Directory to scan recursively for .ico files.
        progress_callback: Optional callable receiving an integer 0..100
            progress percentage as conversion proceeds.

    Returns:
        A list of per-file status strings, one per discovered .ico file.

    Raises:
        ValueError: If ``folder_path`` is not a string, does not exist, or is
            not a directory, or if no .ico files are found.
        RuntimeError: If the icnsutil dependency is missing or a conversion
            fails unexpectedly.
    """
    if not isinstance(folder_path, str)