#!/usr/bin/env python3
"""
assets/file_renamer.py — core rename logic for the AutoName app.

gather_folders(root, recursive, skip_hidden) -> list[Path]
    Every folder (root included) that contains at least one non-hidden
    file, in top-down order. Each entry is a folder whose files will be
    renamed using that folder's own name.

rename_folder(folder, pad, start_index, skip_hidden) -> (renamed, errors)
    Renames every file directly inside `folder` to
    "<folder.name>_<sequence>" (zero-padded), preserving each file's
    original extension. Uses a two-phase temp rename so files never
    collide with each other mid-run, and so re-running on an
    already-renamed folder is always safe (no accidental overwrites,
    no A<->B swap issues).
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path


def gather_folders(root: Path, recursive: bool = True,
                   skip_hidden: bool = True) -> list[Path]:
    """Return every folder under `root` (root included) that has at least
    one file directly inside it. If recursive is False, only `root`
    itself is considered."""
    root = Path(root)

    if not recursive:
        try:
            has_files = any(
                f.is_file() and not (skip_hidden and f.name.startswith("."))
                for f in root.iterdir()
            )
        except OSError:
            return []
        return [root] if has_files else []

    folders: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        if skip_hidden:
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            filenames = [f for f in filenames if not f.startswith(".")]
        if filenames:
            folders.append(Path(dirpath))

    return folders


def _sort_key(p: Path):
    return p.name.lower()


def rename_folder(folder: Path, pad: int = 2, start_index: int = 1,
                  skip_hidden: bool = True) -> tuple[int, int]:
    """Renames all files directly inside `folder` (non-recursive) using
    folder.name as the prefix. Returns (renamed_count, error_count)."""
    folder = Path(folder)
    folder_name = folder.name

    try:
        files = [f for f in folder.iterdir() if f.is_file()]
    except OSError:
        return 0, 1

    if skip_hidden:
        files = [f for f in files if not f.name.startswith(".")]

    if not files:
        return 0, 0

    files.sort(key=_sort_key)

    # Phase 1: stage every file under a unique temp name in the same folder.
    # This guarantees no two files ever fight over the same target name,
    # even if the folder was already partially renamed in a previous run.
    staged: list[tuple[Path, str, str]] = []  # (temp_path, suffix, original_name)
    errors = 0
    for f in files:
        temp_path = folder / f".__rename_tmp_{uuid.uuid4().hex}{f.suffix}"
        try:
            f.rename(temp_path)
            staged.append((temp_path, f.suffix, f.name))
        except OSError:
            errors += 1

    # Phase 2: move staged files to their final sequential name.
    renamed = 0
    idx = start_index
    for temp_path, suffix, original_name in staged:
        new_name = f"{folder_name}_{str(idx).zfill(pad)}{suffix}"
        new_path = folder / new_name

        bump = 1
        while new_path.exists() and new_path != temp_path:
            new_name = f"{folder_name}_{str(idx).zfill(pad)}_{bump}{suffix}"
            new_path = folder / new_name
            bump += 1

        try:
            temp_path.rename(new_path)
            renamed += 1
            idx += 1
        except OSError:
            errors += 1
            # best-effort restore of the original name if we're stuck
            if temp_path.exists():
                try:
                    temp_path.rename(folder / original_name)
                except OSError:
                    pass

    return renamed, errors