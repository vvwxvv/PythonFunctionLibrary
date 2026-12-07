"""
fc_engines.py
-------------
The two processing engines:

    FileCollector   — copy files matching given extensions into one folder
    AutoOrganiser   — sort files into images/ pdf/ docs/ others/ sub-folders

Both engines are stateless workers: construct with a config, call .run(),
get back a typed report.  All I/O side-effects are confined here; types,
helpers, logging, and CSV writing live in their own modules.
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import List, Optional

from src.assets.create_csv_log import write_csv_log
from src.assets.get_logger  import get_logger
from src.assets.classify_file_types   import (
    CATEGORY_FOLDER,
    CollectionReport,
    CollectorConfig,
    FileResult,
    OrganiseReport,
    OrganiserConfig,
    classify,
    is_under,
    resolve_dest,
)


# ---------------------------------------------------------------------------
# MODE 1 — FileCollector
# ---------------------------------------------------------------------------

class FileCollector:
    """Copy files matching specific extensions into a single destination folder."""

    def __init__(self, config: CollectorConfig) -> None:
        self.cfg = config
        self.log = get_logger("FileCollector", config.log_level)

    def run(self) -> CollectionReport:
        report = CollectionReport(config=self.cfg)
        self._validate()
        self._prepare_dest()

        matched = self._scan()
        self.log.info("Found %d matching file(s) under %s", len(matched), self.cfg.source_dir)

        for src in matched:
            report.results.append(self._process(src))

        report.finished = _now()
        self.log.info(report.summary())
        return report

    # ── private ─────────────────────────────────────────────────────────── #

    def _validate(self) -> None:
        _assert_source(self.cfg.source_dir)

    def _prepare_dest(self) -> None:
        if self.cfg.dry_run:
            self.log.info("[DRY RUN] Would create: %s", self.cfg.dest_dir)
            return
        self.cfg.dest_dir.mkdir(parents=True, exist_ok=True)

    def _scan(self) -> List[Path]:
        exts = {f".{e}" for e in self.cfg.formats}
        glob = "**/*" if self.cfg.recursive else "*"
        return sorted(
            p for p in self.cfg.source_dir.glob(glob)
            if p.is_file() and p.suffix.lower() in exts
        )

    def _process(self, src: Path) -> FileResult:
        size = src.stat().st_size

        if self.cfg.dry_run:
            self.log.info("[DRY RUN] Would copy: %s", src.name)
            return FileResult(source=src, destination=None,
                              category="manual", status="dry_run",
                              size_bytes=size)

        dest = resolve_dest(src, self.cfg.dest_dir, self.cfg.on_conflict)

        if dest is None:
            self.log.info("Skipped (exists): %s", src.name)
            return FileResult(source=src, destination=self.cfg.dest_dir / src.name,
                              category="manual", status="skipped",
                              size_bytes=size)

        return _copy(src, dest, category="manual", log=self.log)


# ---------------------------------------------------------------------------
# MODE 2 — AutoOrganiser
# ---------------------------------------------------------------------------

class AutoOrganiser:
    """
    Scan *source_dir* and sort every file into category sub-folders:

        <dest>/images/    image formats
        <dest>/pdf/       PDF files
        <dest>/docs/      office / text documents
        <dest>/others/    everything else (unless include_others=False)

    A CSV audit log is written to <dest>/organise_log_<timestamp>.csv.
    """

    def __init__(self, config: OrganiserConfig) -> None:
        self.cfg = config
        self.log = get_logger("AutoOrganiser", config.log_level)

    def run(self) -> OrganiseReport:
        report = OrganiseReport(config=self.cfg)
        self._validate()

        all_files = self._scan()
        self.log.info("Found %d file(s) to organise under %s",
                      len(all_files), self.cfg.source_dir)

        for src in all_files:
            result = self._process(src)
            if result:
                report.results.append(result)

        report.finished = _now()

        if not self.cfg.dry_run:
            report.log_path = write_csv_log(
                results  = report.results,
                dest_dir = self.cfg.dest_dir,
                started  = report.started,
            )
            self.log.info("CSV log → %s", report.log_path)

        self.log.info(report.summary())
        return report

    # ── private ─────────────────────────────────────────────────────────── #

    def _validate(self) -> None:
        _assert_source(self.cfg.source_dir)

    def _scan(self) -> List[Path]:
        glob = "**/*" if self.cfg.recursive else "*"
        return sorted(
            p for p in self.cfg.source_dir.glob(glob)
            if p.is_file() and not is_under(p, self.cfg.dest_dir)
        )

    def _process(self, src: Path) -> Optional[FileResult]:
        category = classify(src.suffix)

        if category == "other" and not self.cfg.include_others:
            self.log.debug("Skipping unrecognised type: %s", src.name)
            return None

        size       = src.stat().st_size
        cat_folder = self.cfg.dest_dir / CATEGORY_FOLDER[category]

        if self.cfg.dry_run:
            dest_preview = cat_folder / src.name
            self.log.info("[DRY RUN] %-8s  %s  →  %s",
                          category.upper(), src.name, dest_preview)
            return FileResult(source=src, destination=dest_preview,
                              category=category, status="dry_run",
                              size_bytes=size)

        cat_folder.mkdir(parents=True, exist_ok=True)
        dest = resolve_dest(src, cat_folder, self.cfg.on_conflict)

        if dest is None:
            self.log.info("Skipped (exists): %-8s %s", category, src.name)
            return FileResult(source=src, destination=cat_folder / src.name,
                              category=category, status="skipped",
                              size_bytes=size)

        return _copy(src, dest, category=category, log=self.log)


# ---------------------------------------------------------------------------
# Shared helpers (private to this module)
# ---------------------------------------------------------------------------

def _assert_source(path: Path) -> None:
    if not path.exists():
        raise FileNotFoundError(f"Source not found: {path}")
    if not path.is_dir():
        raise NotADirectoryError(f"Not a directory: {path}")


def _copy(src: Path, dest: Path, category: str,
          log: logging.Logger) -> FileResult:
    size = src.stat().st_size
    try:
        shutil.copy2(src, dest)
        log.info("Copied  %-8s  %-40s  →  %s", category.upper(), src.name, dest.name)
        return FileResult(source=src, destination=dest,
                          category=category, status="copied",
                          size_bytes=size)
    except Exception as exc:
        log.error("Error copying %s: %s", src, exc)
        return FileResult(source=src, destination=dest,
                          category=category, status="error",
                          error=str(exc))


def _now():
    from datetime import datetime
    return datetime.now()