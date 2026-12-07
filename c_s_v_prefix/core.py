#!/usr/bin/env python3
"""
csv_prefix_tool.py — headless CSV column-prefix + export utility.

No UI, no pandas, no tkinter, no PyQt. Pure functions in, pure functions
out; the CLI at the bottom is a thin wrapper.

Rule: whatever you type is prepended, exactly as typed, to every value in
the chosen header(s). No trailing-slash guessing, no "already looks like a
URL" skipping, no de-duplication of the prefix. Run it twice and the value
gets it twice — that is intentional.

    img_url value : rose_garden_01.jpg
    prefix        : https://www/xx/
    result        : https://www/xx/rose_garden_01.jpg

Examples
--------
    python csv_prefix_tool.py images.csv --prefix https://www/xx/ --columns img_url
    python csv_prefix_tool.py images.csv -p https://www/xx/ -c img_url -d ./exports
    python csv_prefix_tool.py images.csv -p https://www/xx/ -c img_url,thumb_url
    python csv_prefix_tool.py images.csv --list-headers

Use as a library
----------------
    from csv_prefix_tool import read_csv, apply_prefix, write_csv

    headers, rows = read_csv("images.csv")
    rows, n = apply_prefix(rows, ["img_url"], "https://www/xx/")
    write_csv("out.csv", headers, rows)
"""

from __future__ import annotations

import argparse
import csv
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

Row = Dict[str, str]

# strips a previously appended "_prefixed_04_08_2026_14_20" so repeat exports
# don't grow a tail of timestamps
EXPORT_SUFFIX_RE = re.compile(r"_prefixed_\d{2}_\d{2}_\d{4}_\d{2}_\d{2}$")


class CsvToolError(Exception):
    """Any expected, user-facing failure."""


# --------------------------------------------------------------------------- #
# Prefix
# --------------------------------------------------------------------------- #


def prefix_value(value: str, prefix: str) -> str:
    """
    Prepend `prefix` to `value`, exactly as given.

    Empty cells stay empty — that is the only exception.
    """
    value = (value or "").strip()
    if not value or not prefix:
        return value
    return prefix + value


def apply_prefix(
    rows: Sequence[Row],
    columns: Sequence[str],
    prefix: str,
) -> Tuple[List[Row], int]:
    """
    Return a new row list with `prefix` prepended in every listed column.

    Returns (rows, number_of_cells_changed).
    """
    changed = 0
    out: List[Row] = []

    for row in rows:
        new_row = dict(row)
        for col in columns:
            if col not in new_row:
                continue
            before = (new_row[col] or "").strip()
            after = prefix_value(before, prefix)
            if after != before:
                changed += 1
            new_row[col] = after
        out.append(new_row)

    return out, changed


def resolve_columns(
    headers: Sequence[str],
    requested: Optional[Sequence[str]] = None,
    all_columns: bool = False,
) -> List[str]:
    """
    Turn user input into a validated list of column names.

    Matching is case-insensitive and whitespace-tolerant; the returned names
    are the exact header spellings from the file.
    """
    if all_columns:
        return list(headers)

    if not requested:
        raise CsvToolError(
            "No header selected. Use --columns img_url (comma-separated) or --all-columns."
        )

    lookup = {h.strip().lower(): h for h in headers}
    resolved: List[str] = []
    missing: List[str] = []

    for name in requested:
        key = name.strip().lower()
        if key in lookup:
            if lookup[key] not in resolved:
                resolved.append(lookup[key])
        else:
            missing.append(name)

    if missing:
        raise CsvToolError(
            f"Header(s) not found in CSV: {', '.join(missing)}. "
            f"Available headers: {', '.join(headers)}"
        )

    return resolved


# --------------------------------------------------------------------------- #
# CSV I/O
# --------------------------------------------------------------------------- #


def read_csv(input_csv: str) -> Tuple[List[str], List[Row]]:
    """Read a CSV into (headers, rows). Handles UTF-8 with or without BOM."""
    path = Path(input_csv).expanduser()

    if not path.exists():
        raise CsvToolError(f"CSV file does not exist: {path}")
    if not path.is_file():
        raise CsvToolError(f"Path is not a file: {path}")
    if not os.access(path, os.R_OK):
        raise CsvToolError(f"No read permission for file: {path}")

    try:
        with open(path, "r", newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            headers = [h for h in (reader.fieldnames or []) if h is not None]
            if not headers:
                raise CsvToolError(f"CSV has no header row: {path}")
            rows = [{h: (row.get(h) or "") for h in headers} for row in reader]
    except UnicodeDecodeError as exc:
        raise CsvToolError(f"Could not decode {path} as UTF-8: {exc}")
    except OSError as exc:
        raise CsvToolError(f"Error reading CSV: {exc}")

    return headers, rows


def write_csv(output_csv: str, headers: Sequence[str], rows: Sequence[Row]) -> str:
    """Write rows to `output_csv`, creating the parent directory if needed."""
    path = Path(output_csv).expanduser()
    parent = path.parent if str(path.parent) else Path(".")

    try:
        parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise CsvToolError(f"Could not create output directory {parent}: {exc}")

    if not os.access(parent, os.W_OK):
        raise CsvToolError(f"No write permission for directory: {parent}")

    try:
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(headers), extrasaction="ignore")
            writer.writeheader()
            for row in rows:
                writer.writerow({h: row.get(h, "") for h in headers})
    except OSError as exc:
        raise CsvToolError(f"Error writing CSV: {exc}")

    return str(path)


def export_path(source_csv: str, output_dir: Optional[str] = None) -> str:
    """
    Timestamped export path in `output_dir`, or beside the source CSV.

    An earlier export suffix on the source name is stripped first, so
    re-running never produces name_prefixed_..._prefixed_....csv
    """
    source = Path(source_csv).expanduser()
    stem = EXPORT_SUFFIX_RE.sub("", source.stem)
    stamp = datetime.now().strftime("%d_%m_%Y_%H_%M")
    folder = Path(output_dir).expanduser() if output_dir else source.parent
    return str(folder / f"{stem}_prefixed_{stamp}.csv")


# --------------------------------------------------------------------------- #
# One call that does the whole job
# --------------------------------------------------------------------------- #


def process_csv(
    input_csv: str,
    prefix: str,
    columns: Optional[Sequence[str]] = None,
    all_columns: bool = False,
    output: Optional[str] = None,
    output_dir: Optional[str] = None,
    dry_run: bool = False,
) -> Dict[str, object]:
    """
    Read → prefix → write. Returns:

        {"headers": [...], "rows": [...], "row_count": int,
         "cells_changed": int, "columns": [...], "output_path": str | None}

    With dry_run=True nothing is written and output_path is None.
    """
    headers, rows = read_csv(input_csv)
    resolved = resolve_columns(headers, columns, all_columns)
    rows, cells_changed = apply_prefix(rows, resolved, prefix)

    output_path: Optional[str] = None
    if not dry_run:
        output_path = output or export_path(input_csv, output_dir)
        write_csv(output_path, headers, rows)

    return {
        "headers": headers,
        "rows": rows,
        "row_count": len(rows),
        "cells_changed": cells_changed,
        "columns": resolved,
        "output_path": output_path,
    }


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def _split_columns(raw: Optional[str]) -> Optional[List[str]]:
    if not raw:
        return None
    return [part.strip() for part in raw.split(",") if part.strip()]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="csv_prefix_tool",
        description="Prepend a prefix to selected CSV columns and export the result.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "example:\n"
            "  python csv_prefix_tool.py images.csv -p https://www/xx/ -c img_url -d ./exports\n"
        ),
    )

    parser.add_argument("input_csv", help="Path to the source CSV file")
    parser.add_argument("-p", "--prefix", default="", help="Prefix, e.g. https://www/xx/")
    parser.add_argument(
        "-c",
        "--columns",
        help="Comma-separated header names to prefix, e.g. img_url,thumb_url",
    )
    parser.add_argument(
        "--all-columns", action="store_true", help="Prefix every column in the file"
    )
    parser.add_argument("-o", "--output", help="Exact output file path")
    parser.add_argument(
        "-d", "--output-dir", help="Export directory; filename is auto-timestamped"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Preview the result without writing"
    )
    parser.add_argument(
        "--preview-rows",
        type=int,
        default=5,
        help="How many rows to print in a dry run (default: 5)",
    )
    parser.add_argument(
        "--list-headers", action="store_true", help="Print the CSV headers and exit"
    )

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        if args.list_headers:
            headers, _ = read_csv(args.input_csv)
            print("Headers: " + ", ".join(headers))
            return 0

        if not args.prefix:
            raise CsvToolError("No prefix given. Use --prefix https://www/xx/")

        result = process_csv(
            args.input_csv,
            prefix=args.prefix,
            columns=_split_columns(args.columns),
            all_columns=args.all_columns,
            output=args.output,
            output_dir=args.output_dir,
            dry_run=args.dry_run,
        )

        print(f"Rows: {result['row_count']}")
        print(f"Prefix: {args.prefix}")
        print(f"Header(s): {', '.join(result['columns'])}")
        print(f"Cells changed: {result['cells_changed']}")

        if args.dry_run:
            print("\n-- dry run, nothing written --")
            headers = result["headers"]
            for row in result["rows"][: max(args.preview_rows, 0)]:
                print(" | ".join(f"{h}={row.get(h, '')}" for h in headers))
        else:
            print(f"Output: {result['output_path']}")

        return 0

    except CsvToolError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())