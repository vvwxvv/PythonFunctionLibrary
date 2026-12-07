#!/usr/bin/env python3
"""
main.py — 1-button GitHub Push shell.

Pick a project folder, and it gets committed and pushed to a new
GitHub repository (created automatically, named after the folder).
"""

import sys
import traceback
from pathlib import Path

from src.assets.github_push_engine import load_env, push_project


def resolve_config(relative_path: str) -> str:
    if hasattr(sys, "_MEIPASS"):
        base_path = Path(sys._MEIPASS)
    else:
        base_path = Path(__file__).parent
    return str(base_path / relative_path)


def push_task(folder_path: str, progress_callback=None) -> str:
    def cb(message, percent):
        if progress_callback and isinstance(percent, (int, float)) and percent >= 0:
            progress_callback(int(percent))

    load_env(resolve_config(".env"))

    result = push_project(folder_path, progress_callback=cb)

    # IMPORTANT: only a normal `return` is treated as success by the shell.
    # A failed result must raise, or the UI will wrongly show "success".
    if not result.get("success"):
        raise RuntimeError(result.get("message", "Push failed for an unknown reason."))

    return result.get("message", "Push completed successfully.")


