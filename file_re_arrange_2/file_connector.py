"""
file_collector.py
-----------------
CLI entry point for the file-collector package.

Delegates all logic to fc_engines; this file owns only argument parsing
and exit-code mapping.

Usage — collect mode
--------------------
    python file_collector.py collect \\
        --source  /path/to/scan \\
        --dest    /path/to/output \\
        --formats png webp pdf doc docx \\
        --recursive \\
        --on-conflict rename \\
        --dry-run

Usage — auto-organise mode
--------------------------
    python file_collector.py organise \\
        --source  /path/to/mixed_folder \\
        --dest    /path/to/sorted \\
        --on-conflict rename \\
        --dry-run

Programmatic usage
------------------
    from fc_engines import FileCollector, AutoOrganiser
    from fc_types   import CollectorConfig, OrganiserConfig

    # collect
    report = FileCollector(CollectorConfig(
        source_dir="...", dest_dir="...", formats=["png", "pdf"],
    )).run()

    # organise
    report = AutoOrganiser(OrganiserConfig(
        source_dir="...", dest_dir="...",
    )).run()
"""

from __future__ import annotations

import argparse
import logging
import sys

from src.assets.file_collector_engines import AutoOrganiser, FileCollector
from src.assets.classify_file_types import CollectorConfig, OrganiserConfig


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_cli() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="file_collector",
        description="Collect or auto-organise files by type.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = root.add_subparsers(dest="mode", required=True)

    # ── collect ──────────────────────────────────────────────────────────── #
    col = sub.add_parser("collect",
                         help="Copy files matching given extensions into one folder.")
    col.add_argument("--source",       required=True)
    col.add_argument("--dest",         required=True)
    col.add_argument("--formats",      nargs="+", required=True, metavar="EXT",
                     help="e.g. png webp pdf doc docx")
    col.add_argument("--recursive",    action="store_true", default=True)
    col.add_argument("--no-recursive", dest="recursive", action="store_false")
    col.add_argument("--on-conflict",  choices=["skip", "overwrite", "rename"],
                     default="rename")
    col.add_argument("--dry-run",      action="store_true")
    col.add_argument("--verbose",      action="store_true")

    # ── organise ─────────────────────────────────────────────────────────── #
    org = sub.add_parser("organise",
                         help="Auto-sort files into images/ pdf/ docs/ others/.")
    org.add_argument("--source",         required=True)
    org.add_argument("--dest",           required=True)
    org.add_argument("--recursive",      action="store_true", default=True)
    org.add_argument("--no-recursive",   dest="recursive", action="store_false")
    org.add_argument("--on-conflict",    choices=["skip", "overwrite", "rename"],
                     default="rename")
    org.add_argument("--skip-others",    action="store_true",
                     help="Ignore files that are not image/pdf/doc")
    org.add_argument("--dry-run",        action="store_true")
    org.add_argument("--verbose",        action="store_true")

    return root


def main() -> int:
    args  = _build_cli().parse_args()
    level = logging.DEBUG if args.verbose else logging.INFO

    try:
        if args.mode == "collect":
            report = FileCollector(CollectorConfig(
                source_dir  = args.source,
                dest_dir    = args.dest,
                formats     = args.formats,
                recursive   = args.recursive,
                on_conflict = args.on_conflict,
                dry_run     = args.dry_run,
                log_level   = level,
            )).run()

        else:  # organise
            report = AutoOrganiser(OrganiserConfig(
                source_dir     = args.source,
                dest_dir       = args.dest,
                recursive      = args.recursive,
                on_conflict    = args.on_conflict,
                include_others = not args.skip_others,
                dry_run        = args.dry_run,
                log_level      = level,
            )).run()

        return 1 if report.errors else 0

    except (FileNotFoundError, NotADirectoryError, ValueError) as exc:
        print(f"[ERROR] Configuration error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())