#!/usr/bin/env python3
"""
assets/file_renamer.py — core rename logic for the AutoName app.

Public entry point: run()
    Renames every file inside each folder under `root` (root included)
    to "<folder.name>_<sequence>" (zero-padded), preserving each file's
    original extension. Uses a two-phase temp rename so files never
    collide with each other mid-run, and so re-running on an
    already-renamed folder is always safe (no accidental overwrites,
    no A<->B swap issues).
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Callable, List, Optional, Tuple


def _gather_folders(root: Path, recursive: bool = True,
                    skip_hidden: bool = True) -> List[Path]:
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

    folders: List[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        if skip_hidden:
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            filenames = [f for f in filenames if not f.startswith(".")]
        if filenames:
            folders.append(Path(dirpath))

    return folders


def _sort_key(p: Path) -> str:
    return p.name.lower()


def _rename_folder(folder: Path, pad: int = 2, start_index: int = 1,
                   skip_hidden: bool = True) -> Tuple[int, int]:
    """Renames all files directly inside `folder` (non-recursive) using
    folder.name as the prefix. Returns (renamed_count, error_count)."""
    folder = Path(folder)
    folder_name = folder.name

    if not folder.is_dir():
        return 0, 1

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
    staged: List[Tuple[Path, str, str]] = []  # (temp_path, suffix, original_name)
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
            # best-effort restore of the original name if we're stuck;
            # a failed restore is itself counted as an additional error
            # rather than silently swallowed.
            if temp_path.exists():
                try:
                    temp_path.rename(folder / original_name)
                except OSError:
                    errors += 1

    return renamed, errors


def run(root_dir: str, recursive: bool = True, skip_hidden: bool = True,
        pad: int = 2, start_index: int = 1,
        progress_callback: Optional[Callable[[int], None]] = None) -> int:
    """Rename every file under each folder in `root_dir` to
    "<folder.name>_<sequence>", preserving extensions.

    Args:
        root_dir: Root directory to scan. Must be an existing directory.
        recursive: If True, process every subfolder; otherwise only root.
        skip_hidden: If True, ignore dot-files and dot-directories.
        pad: Zero-padding width for the sequence number (>= 1).
        start_index: First sequence number to assign (>= 0).
        progress_callback: Optional callable receiving an int 0..100.

    Returns:
        Total number of files successfully renamed.

    Raises:
        ValueError: If `root_dir` is not a valid directory, if `pad`
            or `start_index` are out of range, or if `progress_callback`
            is provided but not callable.
        RuntimeError: If no files could be renamed while errors occurred
            in every processed folder.
    """
    if not isinstance(root_dir, str) or not root_dir.strip():
        raise ValueError("'root_dir' must be a non-empty string path.")
    if not isinstance(pad, int) or pad < 1:
        raise ValueError("'pad' must be an integer >= 1.")
    if not isinstance(start_index, int) or start_index < 0:
        raise ValueError("'start_index' must be an integer >= 0.")
    if progress_callback is not None and not callable(progress_callback):
        raise ValueError("'progress_callback' must be callable or None.")

    root = Path(root_dir).resolve()
    if not root.is_dir():
        raise ValueError(f"'{root_dir}' is not a valid directory.")

    folders = _gather_folders(root, recursive=recursive, skip_hidden=skip_hidden)

    if progress_callback:
        progress_callback(0)

    if not folders:
        if progress_callback:
            progress_callback(100)
        return 0

    total_renamed = 0
    total_errors = 0
    total_folders = len(folders)

    for i, folder in enumerate(folders, 1):
        renamed, errors = _rename_folder(
            folder, pad=pad, start_index=start_index, skip_hidden=skip_hidden
        )
        total_renamed += renamed
        total_errors += errors

        if progress_callback:
            pct = int(i * 100 / total_folders)
            if pct > 100:
                pct = 100
            progress_callback(pct)

    if total_renamed == 0 and total_errors > 0:
        raise RuntimeError(
            f"Failed to rename any files: {total_errors} error(s) across "
            f"{total_folders} folder(s)."
        )

    if progress_callback:
        progress_callback(100)

    return total_renamed
