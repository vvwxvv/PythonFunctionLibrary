# -*- coding: utf-8 -*-
"""
split_journal_docx_to_csv.py — core logic for the Dream Journal CSV app.

Splits dream-journal .docx files into wide CSVs. Point it at a FOLDER and
it scans that folder and every sub-folder for .docx journals and exports
each one to its own CSV, one by one.

DATE DETECTION
  Dates are recognized in every form the journals actually use and are
  normalized to a single canonical "M月D日":
    12月26日        Arabic + 月/日
    04月24日        zero-padded            -> 4月24日
    10.23          dot form               -> 10月23日
    11月·2日        interpunct             -> 11月2日
    八月七日        Chinese numerals       -> 8月7日
    十一月11日      mixed cn month + day   -> 11月11日
    十月三十日      cn tens (三十=30)       -> 10月30日
  A line becomes a new entry when the whole line is a date, or when it
  STARTS with a date and then continues ("10月6日早上梦里..." -> date
  "10月6日", the rest becomes paragraph[0]).

  It is NOT a new entry when:
    - the date is mid-sentence            "现在3月1日了..."      (kept as text)
    - 月 is followed by (（）) not a day    "10月 （友人告梦）"     (kept as text)
    - the body repeats its own header      "12月26日我九点半..."   under
                                            "12月26日" -> date prefix stripped,
                                            "我九点半..." kept as the paragraph
    - a just-opened header is followed by  "2月1日" then "1月31日晚上..."
      an EARLIER date (the previous night) -> kept verbatim in that entry
  But a just-opened empty header followed by a LATER date really is the
  next day ("10月13日" then "十月三十日...") -> a new entry.

CLEANUP
  - separator-only lines (———, ___) are dropped, never stored.

Each remaining line under a date becomes paragraph[0], paragraph[1], ...
(notes are just paragraphs); each row ends with a `mark` (typed in the UI)
and a `createdAt` timestamp (yy_mm_dd_hh_mm_ss), also appended to the file
name. The source .docx is never touched.
"""

from __future__ import annotations

import csv
import logging
import re
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import MappingProxyType
from typing import Callable, Dict, FrozenSet, List, Optional, Tuple


class JournalSplitError(Exception):
    """Raised when a file can't be parsed or written, or a folder is empty."""


# --- number tokens (read-only constants) -----------------------------------
_CN_DIGIT: "MappingProxyType[str, int]" = MappingProxyType(
    {"\u4e00": 1, "\u4e8c": 2, "\u4e09": 3, "\u56db": 4, "\u4e94": 5,
     "\u516d": 6, "\u4e03": 7, "\u516b": 8, "\u4e5d": 9})  # 一..九
_CN_CHARS: str = "\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u5341"  # 一..九十
_FW: "MappingProxyType[int, int]" = MappingProxyType(
    {ord("\uff10") + i: ord("0") + i for i in range(10)})  # ０-９ -> 0-9
_NUM: str = rf"(?:[\d\uff10-\uff19]{{1,2}}|[{_CN_CHARS}]{{1,3}})"  # arabic or cn 1..31
# units that must NOT follow a dot-form date (so "2.5小时" isn't read as 2月5日)
_DOT_UNITS: FrozenSet[str] = frozenset(
    "\u5c0f\u65f6\u4e2a\u79d2\u5206\u7c73\u500d\u6b21\u5929\u5c81"
    "\u5e74\u4e07\u5343\u767e\u5757\u5143\u5ea6\u516c\u5398\u5347"
    "\u6beb\u70b9\u534a\u53ea\u676f\u74f6\u5c42\u697c")


def _to_int(tok: str) -> int:
    """'04' -> 4, '十一' -> 11, '三十一' -> 31, '八' -> 8.  0 if unparseable."""
    tok = tok.strip().translate(_FW)
    if tok.isdigit():
        return int(tok)
    if "\u5341" in tok:                       # contains 十
        left, _, right = tok.partition("\u5341")
        tens = _CN_DIGIT.get(left, 1) if left else 1
        ones = _CN_DIGIT.get(right, 0) if right else 0
        return tens * 10 + ones
    return _CN_DIGIT.get(tok, 0)


# --- date line matchers ----------------------------------------------------
# month/日 form: cn or arabic month + optional interpunct + day + optional 日/号
_MD_RE = re.compile(
    rf"^\s*({_NUM})\s*\u6708\s*[\u00b7\u30fb]?\s*({_NUM})\s*([\u65e5\u53f7])?")
# dot form: 10.23 (day not followed by another digit, so not 10.235)
_DOT_RE = re.compile(r"^\s*([\d\uff10-\uff19]{1,2})\s*[.\uff0e]\s*([\d\uff10-\uff19]{1,2})(?!\d)")
# separator-only line
SEPARATOR_RE = re.compile(r"^[\s\-\u2014\u2013\u2015_\uff0d]+$")

TIMESTAMP_FMT = "%y_%m_%d_%H_%M_%S"       # 26_08_11_14_30_05


def _match_date(s: str) -> Optional[Tuple[str, str, bool]]:
    """Return (canonical 'M月D日', rest, had_delimiter) or None."""
    m = _MD_RE.match(s)
    if m:
        mon, day = _to_int(m.group(1)), _to_int(m.group(2))
        if 1 <= mon <= 12 and 1 <= day <= 31:
            return f"{mon}\u6708{day}\u65e5", s[m.end():].strip(), bool(m.group(3))
    m = _DOT_RE.match(s)
    if m:
        mon = int(str(m.group(1)).translate(_FW))
        day = int(str(m.group(2)).translate(_FW))
        rest = s[m.end():].strip()
        if 1 <= mon <= 12 and 1 <= day <= 31 and not (rest and rest[0] in _DOT_UNITS):
            return f"{mon}\u6708{day}\u65e5", rest, True
    return None


def _date_key(canonical: str) -> Tuple[int, int]:
    m = re.match(r"(\d+)\u6708(\d+)\u65e5", canonical)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def _find_journals(root: Path) -> List[Path]:
    """Recursively find .docx files under root, skipping Word temp/hidden files."""
    found = [p for p in root.rglob("*.docx")
             if p.is_file() and not p.name.startswith(("~$", "."))]
    return sorted(found, key=lambda x: str(x).lower())


@dataclass
class _SplitConfig:
    encoding: str = "utf-8-sig"


class _JournalSplitter:
    """Internal helper. Not part of the public API — use :func:`run`."""

    def __init__(self, config: _SplitConfig,
                 logger: Optional[logging.Logger] = None) -> None:
        self.config = config
        self.logger = logger or logging.getLogger("journal_splitter")

    @staticmethod
    def _iter_lines(document) -> List[str]:
        lines: List[str] = []
        for p in document.paragraphs:
            for raw in p.text.splitlines():
                s = raw.strip()
                if not s or SEPARATOR_RE.match(s):
                    continue
                lines.append(s)
        return lines

    def _parse(self, document) -> List[Dict[str, object]]:
        entries: List[Dict[str, object]] = []
        current: Optional[Dict[str, object]] = None
        for s in self._iter_lines(document):
            hit = _match_date(s)
            if hit is None:
                if current is not None:
                    current["paragraphs"].append(s)  # ordinary text
                continue

            date, rest, had_delim = hit

            # whole line is a date -> always a fresh entry
            if not rest:
                current = {"date": date, "paragraphs": []}
                entries.append(current)
                continue

            # inline: line starts with a date then keeps going. Require a real
            # delimiter (日/号 or the dot) so we don't grab a stray "3月2某".
            if not had_delim:
                if current is not None:
                    current["paragraphs"].append(s)
                continue

            if current is None:
                current = {"date": date, "paragraphs": [rest]}
                entries.append(current)
            elif current["date"] == date:
                # body repeats its own header -> drop the date, keep the text
                current["paragraphs"].append(rest)
            elif (not current["paragraphs"]
                  and _date_key(date) <= _date_key(current["date"])):
                # empty header + an EARLIER date = the previous night -> keep whole
                current["paragraphs"].append(s)
            else:
                current = {"date": date, "paragraphs": [rest]}
                entries.append(current)
        return entries

    # ---- one file ---------------------------------------------------------
    def split(self, source: Path, output_root: Path, mark: str = "",
              created_at: Optional[str] = None,
              progress_callback: Optional[Callable[[int], None]] = None) -> Path:
        try:
            import docx  # python-docx — imported here so a missing dep is a clear error
        except ImportError as exc:
            raise JournalSplitError(
                "python-docx is not installed. Add 'python-docx' to the build.") from exc

        if not source.is_file():
            raise JournalSplitError(f"'{source}' is not a valid file.")
        try:
            document = docx.Document(str(source))
        except Exception as exc:
            raise JournalSplitError(
                f"Could not open '{source.name}': {exc}") from exc

        # Manage the document resource with a context manager so the
        # underlying file handle is always released, even on error.
        with closing(document):
            if not created_at:
                created_at = datetime.now().strftime(TIMESTAMP_FMT)
            mark = (mark or "").strip()

            if progress_callback:
                progress_callback(20)
            entries = self._parse(document)

        if not entries:
            raise JournalSplitError(
                "No date entries like '1\u67081\u65e5' were found in this document.")

        max_paras = max(len(e["paragraphs"]) for e in entries)
        self.logger.info("  %s: %d date entries \u00b7 up to %d paragraphs.",
                         source.name, len(entries), max_paras)
        if progress_callback:
            progress_callback(60)

        output_root.mkdir(parents=True, exist_ok=True)
        output_path = output_root / f"{source.stem}_{created_at}.csv"
        dup = 2
        while output_path.exists():
            output_path = output_root / f"{source.stem}_{created_at}_{dup}.csv"
            dup += 1

        header = (["date"]
                  + [f"paragraph[{i}]" for i in range(max_paras)]
                  + ["mark", "createdAt"])

        try:
            with open(output_path, "w", newline="",
                      encoding=self.config.encoding) as f:
                writer = csv.writer(f)
                writer.writerow(header)
                n = len(entries)
                for idx, e in enumerate(entries):
                    if progress_callback and idx % 25 == 0:
                        progress_callback(60 + int(idx / n * 40))
                    row = [e["date"]]
                    row += e["paragraphs"] + [""] * (max_paras - len(e["paragraphs"]))
                    row += [mark, created_at]
                    writer.writerow(row)
        except OSError as exc:
            raise JournalSplitError(f"Could not write output CSV: {exc}") from exc

        self.logger.info("  -> %s", output_path.name)
        return output_path

    # ---- a whole folder tree ---------------------------------------------
    def split_batch(self, input_dir: Path, output_dir: str = "", mark: str = "",
                    created_at: Optional[str] = None,
                    progress_callback: Optional[Callable[[int], None]] = None
                    ) -> Tuple[List[Tuple[Path, Path]], List[Tuple[Path, str]]]:
        if not input_dir.is_dir():
            raise JournalSplitError(f"'{input_dir}' is not a valid folder.")

        if not created_at:
            created_at = datetime.now().strftime(TIMESTAMP_FMT)

        sources = _find_journals(input_dir)
        if not sources:
            raise JournalSplitError(
                f"No .docx files found in '{input_dir}' or its sub-folders.")

        self.logger.info("Found %d .docx file(s) under %s",
                         len(sources), input_dir)

        results: List[Tuple[Path, Path]] = []
        errors: List[Tuple[Path, str]] = []
        n = len(sources)

        for k, src in enumerate(sources):
            out_root = Path(output_dir) if output_dir else src.parent

            def sub_progress(p: int, _k: int = k) -> None:
                if progress_callback:
                    progress_callback(int((_k + p / 100) / n * 100))

            try:
                out = self.split(src, out_root, mark=mark,
                                 created_at=created_at,
                                 progress_callback=sub_progress)
                results.append((src, out))
            except JournalSplitError as exc:
                self.logger.warning("Skipped %s: %s", src.name, exc)
                errors.append((src, str(exc)))

        if progress_callback:
            progress_callback(100)

        return results, errors


def run(input_dir: str, output_dir: str = "", mark: str = "",
        progress_callback: Optional[Callable[[int], None]] = None) -> str:
    """Split every dream-journal .docx under a folder into wide CSV files.

    Scans ``input_dir`` and all its sub-folders for ``.docx`` journals and
    exports each one to its own CSV (one row per dated entry, columns
    ``date``, ``paragraph[0..n]``, ``mark``, ``createdAt``). The source
    documents are never modified.

    Args:
        input_dir: Folder to scan recursively for ``.docx`` journals.
        output_dir: Folder to write CSVs into. Empty means write each CSV
            next to its source document.
        mark: Free-text tag appended to every row and to the file name.
        progress_callback: Optional callable receiving an integer 0..100
            progress percentage as files are processed.

    Returns:
        A human-readable summary string, e.g.
        ``"Exported 3 of 4 file(s); 1 skipped."``.

    Raises:
        ValueError: If ``input_dir`` is not a string, is empty, or is not an
            existing directory.
        RuntimeError: If no ``.docx`` files are found, if ``python-docx`` is
            missing, or if every discovered file fails to parse or write.
    """
    if not isinstance(input_dir, str) or not input_dir.strip():
        raise ValueError("Please choose a folder that contains your .docx journals.")
    if not isinstance(output_dir, str):
        raise ValueError("Output folder must be a text path.")
    if not isinstance(mark, str):
        raise ValueError("Mark must be text.")

    root = Path(input_dir).expanduser()
    if not root.is_dir():
        raise ValueError(f"'{input_dir}' is not a valid folder.")

    logger = logging.getLogger("journal_splitter")
    splitter = _JournalSplitter(_SplitConfig(), logger=logger)

    try:
        results, errors = splitter.split_batch(
            root, output_dir=output_dir, mark=mark,
            progress_callback=progress_callback)
    except JournalSplitError as exc:
        raise RuntimeError(str(exc)) from exc

    if not results:
        detail = "; ".join(f"{p.name}: {msg}" for p, msg in errors[:3])
        raise RuntimeError(
            f"No journals could be exported. {detail}" if detail
            else "No journals could be exported.")

    if progress_callback:
        progress_callback(100)

    summary = f"Exported {len(results)} of {len(results) + len(errors)} file(s)"
    if errors:
        summary += f"; {len(errors)} skipped."
    else:
        summary += "."
    return summary
