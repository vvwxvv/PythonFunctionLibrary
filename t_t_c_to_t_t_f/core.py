"""
convert_ttc_to_ttf.py — core conversion logic for TTC to TTF Converter.

Walks an input folder recursively for .ttc font collections and splits every
embedded font out into its own standalone .ttf, saved flat into an output
folder. Overwrite protection is applied so existing files are never clobbered.
"""

import os
from contextlib import contextmanager
from typing import Callable, Iterator, List, Optional

from fontTools.ttLib import TTCollection


def _find_ttc_files(root_folder: str) -> List[str]:
    """Recursively collect every .ttc path under root_folder, at any depth."""
    ttc_files: List[str] = []
    for dirpath, _, filenames in os.walk(root_folder):
        for f in filenames:
            if f.lower().endswith(".ttc"):
                ttc_files.append(os.path.join(dirpath, f))
    return ttc_files


def _unique_path(output_folder: str, base_name: str, suffix: str) -> str:
    """Return a non-existing .ttf path, appending a counter if needed."""
    out_path = os.path.join(output_folder, f"{base_name}{suffix}.ttf")
    counter = 1
    while os.path.exists(out_path):
        out_path = os.path.join(output_folder, f"{base_name}{suffix}_{counter}.ttf")
        counter += 1
    return out_path


@contextmanager
def _open_collection(ttc_path: str) -> Iterator[TTCollection]:
    """Open a TTCollection and guarantee it is closed on exit."""
    collection = TTCollection(ttc_path)
    try:
        yield collection
    finally:
        close = getattr(collection, "close", None)
        if callable(close):
            close()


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

    if not os.path.isdir(input_folder):
        raise ValueError(f"'{input_folder}' is not a valid directory.")

    try:
        os.makedirs(output_folder, exist_ok=True)
    except OSError as exc:
        raise RuntimeError(
            f"Could not create output folder '{output_folder}': {exc}"
        ) from exc

    ttc_files = _find_ttc_files(input_folder)
    total = len(ttc_files)

    if total == 0:
        if progress_callback:
            progress_callback(100)
        return []

    if progress_callback:
        progress_callback(0)

    written: List[str] = []
    for index, ttc_path in enumerate(ttc_files, start=1):
        base_name = os.path.splitext(os.path.basename(ttc_path))[0]

        try:
            with _open_collection(ttc_path) as collection:
                fonts = list(collection.fonts)
                if not fonts:
                    raise RuntimeError(
                        f"TTC collection '{ttc_path}' contains no fonts."
                    )

                for idx, font in enumerate(fonts):
                    try:
                        family_name = font["name"].getDebugName(1)
                    except (KeyError, AttributeError):
                        family_name = None
                    if family_name is not None:
                        family_name = family_name.strip()
                    if not family_name:
                        family_name = str(idx)
                    suffix = f"_{family_name}"
                    out_path = _unique_path(output_folder, base_name, suffix)

                    try:
                        font.save(out_path)
                    except Exception as exc:
                        raise RuntimeError(
                            f"Failed to save font '{out_path}': {exc}"
                        ) from exc
                    written.append(out_path)
        except RuntimeError:
            raise
        except Exception as exc:
            raise RuntimeError(
                f"Failed to open TTC collection '{ttc_path}': {exc}"
            ) from exc

        if progress_callback:
            progress_callback(int(index * 100 / total))

    if progress_callback:
        progress_callback(100)

    return written
