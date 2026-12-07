#!/usr/bin/env python3
"""
ico_converter.py — Convert .ico files to .icns recursively.

Finds ALL .ico files in the selected folder (including subdirectories),
converts each to .icns in the same directory. Keeps original .ico files.
"""

import io
import os
from PIL import Image


def ico_to_icns(ico_path: str) -> str | None:
    """Convert a single .ico to .icns (saved next to original)."""
    import icnsutil
    try:
        img = Image.open(ico_path).convert("RGBA")
        sz = max(img.size)
        sq = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
        offset = ((sz - img.width) // 2, (sz - img.height) // 2)
        sq.paste(img, offset)

        out_path = os.path.splitext(ico_path)[0] + ".icns"
        icns = icnsutil.IcnsFile()
        icon_specs = [
            ("ic04", 16), ("ic05", 32), ("ic07", 128),
            ("ic08", 256), ("ic09", 512), ("ic10", 1024),
        ]
        for ic_key, target_size in icon_specs:
            r = sq.resize((target_size, target_size), Image.LANCZOS)
            buf = io.BytesIO()
            r.save(buf, format="PNG")
            buf.seek(0)
            icns.add_media(key=ic_key, data=buf.read())
        icns.write(out_path)
        if os.path.isfile(out_path):
            return out_path
    except Exception:
        pass
    return None


def convert_folder(folder_path: str, progress_callback=None) -> list[str]:
    """Find all .ico files in folder + subfolders, convert each to .icns.

    Skips if .icns already exists. Keeps original .ico.
    """
    # Recursively collect all .ico files
    ico_files = []
    for root, _dirs, files in os.walk(folder_path):
        for f in files:
            if f.lower().endswith(".ico"):
                ico_files.append(os.path.join(root, f))

    if not ico_files:
        raise ValueError(f"No .ico files found in {folder_path} or its subfolders.")

    ico_files.sort()
    total = len(ico_files)
    results = []

    for i, ico_path in enumerate(ico_files):
        if progress_callback:
            progress_callback(int((i / total) * 100))

        rel = os.path.relpath(ico_path, folder_path)
        icns_path = os.path.splitext(ico_path)[0] + ".icns"

        if os.path.isfile(icns_path):
            results.append(f"[SKIP] {rel}")
            continue

        out = ico_to_icns(ico_path)
        if out:
            results.append(f"[OK] {rel}")
        else:
            results.append(f"[FAIL] {rel}")

    if progress_callback:
        progress_callback(100)

    return results
