#!/usr/bin/env python3
"""
ico_converter.py — Convert .ico files to .icns recursively.

Finds ALL .ico files in the selected folder (including subdirectories),
converts each to .icns in the same directory. Keeps original .ico files.
"""

import io
import os
from typing import Callable, List, Optional, Tuple

from PIL import Image


ICON_SPECS: Tuple[Tuple[str, int], ...] = (
    ("ic04", 16),
    ("ic05", 32),
    ("ic07", 128),
    ("ic08", 256),
    ("ic09", 512),
    ("ic10", 1024),
)


def _ico_to_icns(ico_path: str) -> str:
    """Convert a single .ico to .icns (saved next to original).

    Args:
        ico_path: Absolute path to the source .ico file.

    Returns:
        The path to the written .icns file.

    Raises:
        RuntimeError: If the icnsutil dependency is missing or conversion fails.
        ValueError: If the source image has zero dimensions.
    """
    try:
        import icnsutil
    except ImportError as exc:
        raise RuntimeError(
            "The 'icnsutil' package is required to write .icns files. "
            "Install it with: pip install icnsutil"
        ) from exc

    try:
        with Image.open(ico_path) as raw:
            img = raw.convert("RGBA")
            if img.width == 0 or img.height == 0:
                raise ValueError(
                    f"Image '{ico_path}' has zero dimensions "
                    f"({img.width}x{img.height})."
                )
            sz = max(img.size)
            sq = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
            offset = ((sz - img.width) // 2, (sz - img.height) // 2)
            sq.paste(img, offset)

        out_path = os.path.splitext(ico_path)[0] + ".icns"
        icns = icnsutil.IcnsFile()
        for ic_key, target_size in ICON_SPECS:
            r = sq.resize((target_size, target_size), Image.LANCZOS)
            buf = io.BytesIO()
            r.save(buf, format="PNG")
            buf.seek(0)
            icns.add_media(key=ic_key, data=buf.read())
        icns.write(out_path)
    except ValueError:
        raise
    except Exception as exc:
        raise RuntimeError(f"Failed to convert '{ico_path}': {exc}") from exc

    if not os.path.isfile(out_path):
        raise RuntimeError(f"Conversion produced no output for '{ico_path}'.")
    return out_path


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
    if not isinstance(folder_path, str):
        raise ValueError("'folder_path' must be a string path to a directory.")
    if not folder_path:
        raise ValueError("'folder_path' must not be empty.")

    root_dir = os.path.abspath(folder_path)
    if not os.path.isdir(root_dir):
        raise ValueError(f"'{folder_path}' is not a valid directory.")

    ico_files: List[str] = []
    for root, _dirs, files in os.walk(root_dir):
        for f in files:
            if f.lower().endswith(".ico"):
                ico_files.append(os.path.join(root, f))

    if not ico_files:
        raise ValueError(
            f"No .ico files found in {folder_path} or its subfolders."
        )

    ico_files.sort()
    total = len(ico_files)
    results: List[str] = []

    for i, ico_path in enumerate(ico_files):
        if progress_callback:
            progress_callback(int((i / total) * 100))

        rel = os.path.relpath(ico_path, root_dir)
        icns_path = os.path.splitext(ico_path)[0] + ".icns"

        if os.path.isfile(icns_path):
            results.append(f"[SKIP] {rel}")
            continue

        try:
            _ico_to_icns(ico_path)
        except (RuntimeError, ValueError) as exc:
            results.append(f"[FAIL] {rel}: {exc}")
            continue
        results.append(f"[OK] {rel}")

    if progress_callback:
        progress_callback(100)

    return results
