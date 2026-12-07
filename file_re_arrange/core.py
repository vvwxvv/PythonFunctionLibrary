"""
fc_types.py
-----------
Shared types, constants, and dataclasses for the file-collector package,
plus the single public entry point ``run`` used by the desktop-app shell.

Import this module wherever you need the canonical data structures, or call
``run`` to perform a collect (single-folder) job.
"""

from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Literal, Optional, Union

# ---------------------------------------------------------------------------
# Extension taxonomy
# ---------------------------------------------------------------------------

IMAGE_EXTS: frozenset[str] = frozenset({
    "png", "jpg", "jpeg", "gif", "webp", "bmp",
    "tiff", "tif", "svg", "ico", "heic", "heif", "raw",
})

PDF_EXTS: frozenset[str] = frozenset({"pdf"})

DOC_EXTS: frozenset[str] = frozenset({
    "doc", "docx", "xls", "xlsx", "ppt", "pptx",
    "odt", "ods", "odp", "rtf", "txt", "csv", "md",
})

CATEGORY_FOLDER: Dict[str, str] = {
    "image": "images",
    "pdf":   "pdf",
    "doc":   "docs",
    "other": "others",
}

# ---------------------------------------------------------------------------
# Aliases
# ---------------------------------------------------------------------------

ConflictStrategy = Literal["skip", "overwrite", "rename"]
Category         = Literal["image", "pdf", "doc", "other", "manual"]
Status           = Literal["copied", "skipped", "dry_run", "error"]

ProgressCallback = Optional[Callable[[int], None]]

# ---------------------------------------------------------------------------
# Core result record
# ---------------------------------------------------------------------------

@dataclass
class FileResult:
    """Outcome record for a single processed file."""
    source:      Path
    destination: Optional[Path]
    category:    str
    status:      Status
    error:       Optional[str] = None
    size_bytes:  int           = 0

# ---------------------------------------------------------------------------
# CollectorConfig + CollectionReport
# ---------------------------------------------------------------------------

@dataclass
class CollectorConfig:
    """Parameters for a collect (single-folder) job."""
    source_dir:  Union[str, Path]
    dest_dir:    Union[str, Path]
    formats:     List[str]
    recursive:   bool             = True
    on_conflict: ConflictStrategy = "rename"
    dry_run:     bool             = False
    log_level:   int              = logging.INFO

    def __post_init__(self) -> None:
        self.source_dir = Path(self.source_dir).expanduser().resolve()
        self.dest_dir   = Path(self.dest_dir).expanduser().resolve()
        self.formats    = [f.lstrip(".").lower() for f in self.formats]
        if not self.formats:
            raise ValueError("At least one format must be specified.")

@dataclass
class CollectionReport:
    """Aggregated results for a collect run."""
    config:   CollectorConfig
    results:  List[FileResult]   = field(default_factory=list)
    started:  datetime           = field(default_factory=datetime.now)
    finished: Optional[datetime] = None

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def copied(self) -> List[FileResult]:
        return [r for r in self.results if r.status == "copied"]

    @property
    def skipped(self) -> List[FileResult]:
        return [r for r in self.results if r.status == "skipped"]

    @property
    def dry_run_items(self) -> List[FileResult]:
        return [r for r in self.results if r.status == "dry_run"]

    @property
    def errors(self) -> List[FileResult]:
        return [r for r in self.results if r.status == "error"]

    @property
    def total_bytes_copied(self) -> int:
        return sum(r.size_bytes for r in self.copied)

    def summary(self) -> str:
        dur = (self.finished - self.started).total_seconds() if self.finished else 0.0
        tag = " [DRY RUN]" if self.config.dry_run else ""
        lines = [
            f"\n{'='*60}",
            f"  FILE COLLECTOR REPORT{tag}",
            f"{'='*60}",
            f"  Source      : {self.config.source_dir}",
            f"  Destination : {self.config.dest_dir}",
            f"  Formats     : {', '.join(self.config.formats)}",
            f"  Recursive   : {self.config.recursive}",
            f"  On conflict : {self.config.on_conflict}",
            f"{'─'*60}",
            f"  Files found : {self.total}",
        ]
        if self.config.dry_run:
            lines.append(f"  Would copy  : {len(self.dry_run_items)}")
        else:
            lines += [
                f"  Copied      : {len(self.copied)}",
                f"  Skipped     : {len(self.skipped)}",
                f"  Errors      : {len(self.errors)}",
                f"  Total size  : {fmt_bytes(self.total_bytes_copied)}",
            ]
        lines += [f"  Duration    : {dur:.2f}s", f"{'='*60}\n"]
        if self.errors:
            lines.append("  ERRORS:")
            for e in self.errors:
                lines.append(f"    {e.source}  →  {e.error}")
            lines.append("")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# OrganiserConfig + OrganiseReport
# ---------------------------------------------------------------------------

@dataclass
class OrganiserConfig:
    """Parameters for an auto-organise job."""
    source_dir:     Union[str, Path]
    dest_dir:       Union[str, Path]
    recursive:      bool             = True
    on_conflict:    ConflictStrategy = "rename"
    dry_run:        bool             = False
    include_others: bool             = True
    log_level:      int              = logging.INFO

    def __post_init__(self) -> None:
        self.source_dir = Path(self.source_dir).expanduser().resolve()
        self.dest_dir   = Path(self.dest_dir).expanduser().resolve()

@dataclass
class OrganiseReport:
    """Aggregated results for an organise run."""
    config:   OrganiserConfig
    results:  List[FileResult]   = field(default_factory=list)
    log_path: Optional[Path]     = None
    started:  datetime           = field(default_factory=datetime.now)
    finished: Optional[datetime] = None

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def copied(self) -> List[FileResult]:
        return [r for r in self.results if r.status == "copied"]

    @property
    def skipped(self) -> List[FileResult]:
        return [r for r in self.results if r.status == "skipped"]

    @property
    def dry_run_items(self) -> List[FileResult]:
        return [r for r in self.results if r.status == "dry_run"]

    @property
    def errors(self) -> List[FileResult]:
        return [r for r in self.results if r.status == "error"]

    @property
    def total_bytes_copied(self) -> int:
        return sum(r.size_bytes for r in self.copied)

    def by_category(self) -> Dict[str, List[FileResult]]:
        cats: Dict[str, List[FileResult]] = {}
        for r in self.results:
            cats.setdefault(r.category, []).append(r)
        return cats

    def summary(self) -> str:
        dur = (self.finished - self.started).total_seconds() if self.finished else 0.0
        tag = " [DRY RUN]" if self.config.dry_run else ""
        lines = [
            f"\n{'='*60}",
            f"  AUTO-ORGANISE REPORT{tag}",
            f"{'='*60}",
            f"  Source      : {self.config.source_dir}",
            f"  Destination : {self.config.dest_dir}",
            f"  Recursive   : {self.config.recursive}",
            f"  On conflict : {self.config.on_conflict}",
            f"{'─'*60}",
            f"  Files found : {self.total}",
        ]
        cats = self.by_category()
        for cat, folder in CATEGORY_FOLDER.items():
            ok = sum(1 for r in cats.get(cat, []) if r.status in ("copied", "dry_run"))
            lines.append(f"  {folder:<10}: {ok} file(s)")
        if not self.config.dry_run:
            lines += [
                f"{'─'*60}",
                f"  Copied      : {len(self.copied)}",
                f"  Skipped     : {len(self.skipped)}",
                f"  Errors      : {len(self.errors)}",
                f"  Total size  : {fmt_bytes(self.total_bytes_copied)}",
            ]
        lines.append(f"  Duration    : {dur:.2f}s")
        if self.log_path:
            lines.append(f"  CSV log     : {self.log_path}")
        lines.append(f"{'='*60}\n")
        if self.errors:
            lines.append("  ERRORS:")
            for e in self.errors:
                lines.append(f"    {e.source}  →  {e.error}")
            lines.append("")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Shared utility helpers
# ---------------------------------------------------------------------------

def classify(ext: str) -> str:
    """Return category key for a normalised extension (no leading dot)."""
    e = ext.lstrip(".").lower()
    if e in IMAGE_EXTS: return "image"
    if e in PDF_EXTS:   return "pdf"
    if e in DOC_EXTS:   return "doc"
    return "other"


def resolve_dest(src: Path, folder: Path,
                 strategy: ConflictStrategy) -> Optional[Path]:
    """
    Return the final destination path inside *folder* with conflict handling.
    Returns None when strategy is 'skip' and the file already exists.
    """
    candidate = folder / src.name
    if not candidate.exists():
        return candidate
    if strategy == "overwrite":
        return candidate
    if strategy == "skip":
        return None
    # rename: append _1, _2, … until free
    stem, suffix = candidate.stem, candidate.suffix
    counter = 1
    while True:
        new = folder / f"{stem}_{counter}{suffix}"
        if not new.exists():
            return new
        counter += 1


def is_under(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def fmt_bytes(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024:
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} PB"


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def run(
    source_dir: Union[str, Path],
    dest_dir: Union[str, Path],
    formats: List[str],
    recursive: bool = True,
    on_conflict: ConflictStrategy = "rename",
    dry_run: bool = False,
    progress_callback: ProgressCallback = None,
) -> CollectionReport:
    """Collect files of the given formats from a source folder into a destination.

    Walks ``source_dir`` (optionally recursively), selects files whose extension
    matches ``formats``, and copies them into ``dest_dir``. Conflict handling is
    controlled by ``on_conflict``. When ``dry_run`` is True, no files are copied
    but the report records what *would* happen.

    Args:
        source_dir: Directory to scan for matching files.
        dest_dir: Directory into which matching files are copied.
        formats: Non-empty list of extensions (with or without leading dot).
        recursive: If True, descend into subdirectories.
        on_conflict: One of ``"skip"``, ``"overwrite"``, ``"rename"``.
        dry_run: If True, simulate without copying.
        progress_callback: Optional callable receiving 0..100 progress.

    Returns:
        A ``CollectionReport`` describing every file considered.

    Raises:
        ValueError: If inputs are invalid (bad paths, empty formats, bad strategy).
        RuntimeError: If the destination cannot be created or a copy fails.
    """
    # --- validate inputs ---------------------------------------------------
    if not isinstance(formats, (list, tuple)) or not formats:
        raise ValueError("'formats' must be a non-empty list of extensions.")
    if on_conflict not in ("skip", "overwrite", "rename"):
        raise ValueError(
            f"Invalid on_conflict '{on_conflict}'; "
            "expected 'skip', 'overwrite', or 'rename'."
        )

    src = Path(source_dir).expanduser().resolve()
    dst = Path(dest_dir).expanduser().resolve()

    if not src.exists():
        raise ValueError(f"Source directory does not exist: {src}")
    if not src.is_dir():
        raise ValueError(f"Source path is not a directory: {src}")
    if dst.exists() and not dst.is_dir():
        raise ValueError(f"Destination path is not a directory: {dst}")

    config = CollectorConfig(
        source_dir=src,
        dest_dir=dst,
        formats=list(formats),
        recursive=recursive,
        on_conflict=on_conflict,
        dry_run=dry_run,
    )

    if not dry_run:
        try:
            dst.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise RuntimeError(f"Cannot create destination directory {dst}: {exc}") from exc

    report = CollectionReport(config=config)

    if progress_callback:
        progress_callback(0)

    # --- gather candidates -------------------------------------------------
    wanted = set(config.formats)
    iterator = src.rglob("*") if recursive else src.glob("*")
    candidates: List[Path] = []
    for p in iterator:
        if not p.is_file():
            continue
        if p.suffix.lstrip(".").lower() in wanted:
            candidates.append(p)

    total = len(candidates)
    if total == 0:
        report.finished = datetime.now()
        if progress_callback:
            progress_callback(100)
        return report

    # --- process -----------------------------------------------------------
    for idx, path in enumerate(candidates, start=1):
        category = classify(path.suffix)
        try:
            size = path.stat().st_size
        except OSError as exc:
            report.results.append(FileResult(
                source=path, destination=None, category=category,
                status="error", error=str(exc), size_bytes=0,
            ))
            _report_progress(progress_callback, idx, total)
            continue

        target = resolve_dest(path, dst, config.on_conflict)
        if target is None:
            report.results.append(FileResult(
                source=path, destination=None, category=category,
                status="skipped", size_bytes=size,
            ))
            _report_progress(progress_callback, idx, total)
            continue

        if dry_run:
            report.results.append(FileResult(
                source=path, destination=target, category=category,
                status="dry_run", size_bytes=size,
            ))
            _report_progress(progress_callback, idx, total)
            continue

        try:
            shutil.copy2(path, target)
        except OSError as exc:
            report.results.append(FileResult(
                source=path, destination=target, category=category,
                status="error", error=str(exc), size_bytes=size,
            ))
        else:
            report.results.append(FileResult(
                source=path, destination=target, category=category,
                status="copied", size_bytes=size,
            ))
        _report_progress(progress_callback, idx, total)

    report.finished = datetime.now()
    if progress_callback:
        progress_callback(100)
    return report


def _report_progress(
    callback: ProgressCallback, done: int, total: int
) -> None:
    """Invoke ``callback`` with a clamped 0..100 percentage."""
    if callback is None or total <= 0:
        return
    pct = int(done * 100 / total)
    if pct > 100:
        pct = 100
    callback(pct)
