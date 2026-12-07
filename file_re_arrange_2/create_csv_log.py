"""
fc_csv_log.py
-------------
Standalone CSV log writer for file-operation results.

Reusable independently of FileCollector / AutoOrganiser — any code that
produces a list of FileResult objects can call write_csv_log() to persist
a structured audit trail.

Usage
-----
    from fc_csv_log import write_csv_log
    from fc_types  import FileResult

    log_path = write_csv_log(
        results  = my_results,          # List[FileResult]
        dest_dir = Path("/output"),      # folder that receives the .csv
        started  = job_start_datetime,  # optional; defaults to now
    )
    print(f"Log written to {log_path}")
"""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from src.assets.classify_file_types import FileResult

# CSV column order — change here to affect all callers
_COLUMNS = [
    "timestamp",
    "original_path",
    "original_folder",
    "destination_path",
    "destination_folder",
    "filename",
    "extension",
    "category",
    "status",
    "size_bytes",
    "error",
]


def write_csv_log(
    results:  List[FileResult],
    dest_dir: Path,
    started:  Optional[datetime] = None,
) -> Path:
    """
    Write *results* to a timestamped CSV file inside *dest_dir*.

    Parameters
    ----------
    results:
        File-operation outcomes to record.
    dest_dir:
        Folder in which the CSV file is created (created if absent).
    started:
        Timestamp recorded in the ``timestamp`` column.
        Defaults to ``datetime.now()``.

    Returns
    -------
    Path
        Absolute path of the written CSV file.
    """
    ts       = (started or datetime.now()).strftime("%Y%m%d_%H%M%S")
    log_path = dest_dir / f"organise_log_{ts}.csv"
    log_path.parent.mkdir(parents=True, exist_ok=True)

    iso_ts = (started or datetime.now()).isoformat()

    with log_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(_COLUMNS)
        for r in results:
            writer.writerow(_row(r, iso_ts))

    return log_path


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _row(r: FileResult, iso_ts: str) -> list:
    dest        = r.destination
    dest_folder = str(dest.parent) if dest else ""
    return [
        iso_ts,
        str(r.source),
        str(r.source.parent),
        str(dest) if dest else "",
        dest_folder,
        r.source.name,
        r.source.suffix.lstrip(".").lower(),
        r.category,
        r.status,
        r.size_bytes,
        r.error or "",
    ]