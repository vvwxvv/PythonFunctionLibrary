# TTC To TTF

Converts a TTC font collection file into individual TTF font files.

## How it works

1. Click the "Select File" button to load your TTC font file.
2. Choose an output folder to save the converted TTF files.
3. Click the "Convert" button to start extracting the fonts.
4. Wait for completion, then check the generated TTF files in the output folder.

## Tips

- A single TTC file may contain multiple fonts, producing several TTF files after conversion.
- Make sure the output folder has write permission, or the conversion will fail.

## Source

- App: TTCToTTFApp
- Module: TTCToTTFApp.py

## Dependencies

- PySide6-Essentials>=6.6
- pyinstaller==6.14.2
- pyinstaller-hooks-contrib==2025.5

## Entry

def run(
    input_folder: str,
    output_folder: str,
    progress_callback: Optional[Callable[[int], None]] = None,
) -> List[str]:
    """Extract every font from all .ttc collections into standalone .ttf files.

    Recursively searches ``input_folder`` for ``.ttc`` collections and writes
    each embedded font as its own ``.ttf`` into ``output_folder`` (flat, no
    subfolders). Existing files are never overwritten; a numeric suffix is
    appended instead.

    If no ``.ttc`` files are found, an empty list is returned and the
    ``progress_callback`` is invoked once with ``100`` to signal completion.

    Args:
        input_folder: Directory to search recursively for ``.ttc`` files.
        output_folder: Directory where extracted ``.ttf`` files are written.
            Created if it does not exist.
        progress_callback: Optional callable receiving an integer percentage
            (0..100) as work progresses.

    Returns:
        A list of the ``.ttf`` file paths that were written. Empty if no
        ``.ttc`` files were found in ``input_folder``.

    Raises:
        ValueError: If ``input_folder`` is not a string, does not exist, or is
            not a directory; or if ``output_folder`` is not a string.
        RuntimeError: If a ``.ttc`` collection cannot be opened, contains no
            fonts, or a font cannot be saved.
    """
    if not isinstance(input_folder, str) or not input_folder:
        raise ValueError("input_folder must be a non-empty string path.")
    if not isinstance(output_folder, str) or not output_folder:
        raise ValueError("output_folder must be a non-empty string path.")

    if not os.path.isdir(input_folder)