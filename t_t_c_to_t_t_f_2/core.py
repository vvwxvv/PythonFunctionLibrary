"""
assets/ttc_to_ttf.py — core conversion logic for TTC to TTF Converter.

convert_ttc_folder() walks input_folder recursively (any depth of
subfolders) for .ttc files, and splits every font inside each
collection out into its own standalone .ttf, saved flat into
output_folder. Status lines are print()'d so main.py's _LogStream can
forward them to the UI log panel.
"""

import os
from fontTools.ttLib import TTCollection


def find_ttc_files(root_folder: str) -> list:
    """Recursively collect every .ttc path under root_folder, at any depth."""
    ttc_files = []
    for dirpath, _, filenames in os.walk(root_folder):
        for f in filenames:
            if f.lower().endswith(".ttc"):
                ttc_files.append(os.path.join(dirpath, f))
    return ttc_files


def convert_ttc_folder(input_folder: str, output_folder: str) -> list:
    """
    Find every .ttc under input_folder (recursively) and extract each
    embedded font as a standalone .ttf into output_folder.

    Returns the list of .ttf paths that were written.
    """
    os.makedirs(output_folder, exist_ok=True)

    ttc_files = find_ttc_files(input_folder)
    print(f"Found {len(ttc_files)} .ttc file(s) under {input_folder}")

    written = []
    for ttc_path in ttc_files:
        base_name = os.path.splitext(os.path.basename(ttc_path))[0]

        try:
            collection = TTCollection(ttc_path)
        except Exception as e:
            print(f"Failed to open {ttc_path}: {e}")
            continue

        for idx, font in enumerate(collection.fonts):
            try:
                family_name = font["name"].getDebugName(1)
            except Exception:
                family_name = None
            suffix = f"_{family_name}" if family_name else f"_{idx}"
            out_path = os.path.join(output_folder, f"{base_name}{suffix}.ttf")

            counter = 1
            while os.path.exists(out_path):
                out_path = os.path.join(output_folder, f"{base_name}{suffix}_{counter}.ttf")
                counter += 1

            font.save(out_path)
            written.append(out_path)

        print(f"Converted: {os.path.basename(ttc_path)} -> {len(collection.fonts)} font(s)")

    print(f"Done. Wrote {len(written)} .ttf file(s) into {output_folder}")
    return written