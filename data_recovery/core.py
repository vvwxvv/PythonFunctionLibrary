import os
import struct
import zipfile
from pathlib import Path
from types import MappingProxyType
from typing import Callable, Optional

_SIGNATURES_RAW = {
    "jpeg": {"header": b"\xff\xd8\xff", "footer": b"\xff\xd9", "max": 50 * 1024 * 1024},
    "png": {"header": b"\x89PNG\r\n\x1a\n", "footer": b"IEND\xaeB`\x82", "max": 50 * 1024 * 1024},
    "gif": {"header": b"GIF8", "footer": b"\x00\x3b", "max": 20 * 1024 * 1024},
    "pdf": {"header": b"%PDF-", "footer": b"%%EOF", "max": 100 * 1024 * 1024},
    "zip": {"header": b"PK\x03\x04", "footer": b"PK\x05\x06", "max": 200 * 1024 * 1024},
    "docx": {"header": b"PK\x03\x04", "footer": b"PK\x05\x06", "max": 200 * 1024 * 1024},
    "mp4": {"header": b"\x00\x00\x00\x18ftyp", "footer": None, "max": 512 * 1024 * 1024},
}

SIGNATURES = MappingProxyType(
    {k: MappingProxyType(v) for k, v in _SIGNATURES_RAW.items()}
)

SUPPORTED_TYPES = tuple(SIGNATURES.keys())

_EXT_MAP = MappingProxyType({
    "jpeg": ".jpg",
    "png": ".png",
    "gif": ".gif",
    "pdf": ".pdf",
    "zip": ".zip",
    "docx": ".docx",
    "mp4": ".mp4",
})


def _read_at(fd: int, offset: int, length: int) -> bytes:
    try:
        return os.pread(fd, length, offset)
    except (AttributeError, OSError):
        os.lseek(fd, offset, os.SEEK_SET)
        return os.read(fd, length)


def _source_size(fd: int) -> int:
    try:
        st = os.fstat(fd)
        if st.st_size > 0:
            return st.st_size
    except OSError:
        pass
    end = os.lseek(fd, 0, os.SEEK_END)
    os.lseek(fd, 0, os.SEEK_SET)
    return end


def _find_footer(fd: int, start: int, footer: bytes, limit: int, chunk: int) -> Optional[int]:
    pos = start
    overlap = len(footer) - 1
    tail = b""
    while pos < limit:
        to_read = min(chunk, limit - pos)
        data = _read_at(fd, pos, to_read)
        if not data:
            break
        buf = tail + data
        idx = buf.find(footer)
        if idx != -1:
            return pos - len(tail) + idx + len(footer)
        tail = buf[-overlap:] if overlap > 0 else b""
        pos += len(data)
    return None


def _validate_carve(path: Path, ftype: str) -> bool:
    try:
        if ftype in ("zip", "docx"):
            try:
                with zipfile.ZipFile(path) as zf:
                    if ftype == "docx":
                        names = zf.namelist()
                        return any(n.startswith("word/") for n in names)
                    return zf.testzip() is None
            except (OSError, zipfile.BadZipFile):
                return True  # 残缺 zip：header 已匹配，尽力恢复
        if ftype == "png":
            with open(path, "rb") as f:
                head = f.read(8)
            return head == SIGNATURES["png"]["header"]
        if ftype == "jpeg":
            with open(path, "rb") as f:
                head = f.read(3)
                f.seek(-2, os.SEEK_END)
                tail = f.read(2)
            return head == SIGNATURES["jpeg"]["header"] and tail == b"\xff\xd9"
        if ftype == "pdf":
            with open(path, "rb") as f:
                head = f.read(5)
            return head == b"%PDF-"
        if ftype == "gif":
            with open(path, "rb") as f:
                head = f.read(4)
            return head == b"GIF8"
        if ftype == "mp4":
            with open(path, "rb") as f:
                head = f.read(12)
            return b"ftyp" in head
    except (OSError, zipfile.BadZipFile, struct.error):
        return False
    return True


def run(
    source_path: str,
    output_dir: str,
    file_types: Optional[list] = None,
    offset_start: int = 0,
    offset_end: Optional[int] = None,
    chunk_size: int = 4 * 1024 * 1024,
    max_file_size: int = 512 * 1024 * 1024,
    validate: bool = True,
    progress_callback: Optional[Callable] = None,
) -> str:
    """Carve recoverable files from a raw disk image by scanning for magic-number signatures.

    Args:
        source_path: Path to a disk image or block device to scan.
        output_dir: Destination folder for recovered files; created if missing.
        file_types: Subset of supported types; None means all supported types.
        offset_start: Byte offset to begin scanning (inclusive).
        offset_end: Byte offset to stop scanning (exclusive); None means end of source.
        chunk_size: Read window size in bytes; must be at least 64 KiB.
        max_file_size: Hard cap on any single carved file in bytes.
        validate: Whether to run format-specific validation on each carve.
        progress_callback: Optional callable receiving an integer percent (0..100).

    Returns:
        A human-readable summary string describing the recovery result.

    Raises:
        ValueError: If inputs are invalid (missing source, bad offsets, unknown types,
            empty source, or output path is not a directory).
        RuntimeError: If the source cannot be opened or read, or output cannot be created.
    """
    if not os.path.exists(source_path):
        raise ValueError(f"Source '{source_path}' does not exist.")
    if offset_start < 0:
        raise ValueError("offset_start must be >= 0.")
    if offset_end is not None and offset_end <= offset_start:
        raise ValueError("offset_end must be greater than offset_start.")
    if chunk_size < 64 * 1024:
        raise ValueError("chunk_size must be at least 64 KiB.")
    if max_file_size <= 0:
        raise ValueError("max_file_size must be positive.")

    if not file_types:  # None / "" / [] -> all types
        selected = list(SUPPORTED_TYPES)
    else:
        if isinstance(file_types, str):
            file_types = [t.strip() for t in file_types.split(",") if t.strip()]
        selected = []
        for t in file_types:
            tl = str(t).lower().strip()
            if tl not in SIGNATURES:
                raise ValueError(f"Unsupported file type: '{t}'.")
            if tl not in selected:
                selected.append(tl)
    if not selected:
        raise ValueError("No file types selected for recovery.")

    out_path = Path(output_dir)
    if out_path.exists() and not out_path.is_dir():
        raise ValueError(f"'{output_dir}' exists but is not a directory.")
    try:
        out_path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise RuntimeError(f"Cannot create output directory '{output_dir}': {exc}") from exc
    if not out_path.is_dir():
        raise ValueError(f"'{output_dir}' is not a directory.")

    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(source_path, flags)
    except OSError as exc:
        raise RuntimeError(f"Cannot open source '{source_path}': {exc}") from exc

    with os.fdopen(fd, "rb", closefd=True) as src:
        raw_fd = src.fileno()
        total = _source_size(raw_fd)
        if total == 0:
            raise ValueError(f"Source '{source_path}' is empty.")

        start = offset_start
        end = total if offset_end is None else min(offset_end, total)
        if end <= start:
            raise ValueError(
                f"Scan range is empty: start={start}, end={end}, source size={total}."
            )

        if progress_callback:
            progress_callback(0)

        headers = []
        for ftype in selected:
            sig = SIGNATURES[ftype]["header"]
            headers.append((ftype, sig))

        counts = {t: 0 for t in selected}
        rejected = 0
        recovered = 0
        span = end - start
        last_pct = -1
        pos = start
        overlap = max(len(sig) for _, sig in headers) - 1
        tail = b""

        while pos < end:
            to_read = min(chunk_size, end - pos)
            data = _read_at(raw_fd, pos, to_read)
            if not data:
                break
            buf = tail + data
            base = pos - len(tail)

            candidates = []
            for ftype, sig in headers:
                idx = 0
                while True:
                    found = buf.find(sig, idx)
                    if found == -1:
                        break
                    candidates.append((base + found, ftype))
                    idx = found + 1
            candidates.sort(key=lambda c: c[0])

            for cand_off, ftype in candidates:
                if cand_off < start:
                    continue
                info = SIGNATURES[ftype]
                footer = info["footer"]
                cap = min(info["max"], max_file_size)
                if footer is not None:
                    fend = _find_footer(
                        raw_fd,
                        cand_off + len(info["header"]),
                        footer,
                        min(end, cand_off + cap),
                        chunk_size,
                    )
                    if fend is None:
                        continue
                    size = fend - cand_off
                else:
                    size = min(cap, end - cand_off)
                if size <= 0 or size > cap:
                    continue

                recovered += 1
                fname = f"recovered_{recovered:05d}{_EXT_MAP[ftype]}"
                dest = out_path / fname
                try:
                    with open(dest, "wb") as out_f:
                        remaining = size
                        rpos = cand_off
                        while remaining > 0:
                            take = min(chunk_size, remaining)
                            blob = _read_at(raw_fd, rpos, take)
                            if not blob:
                                break
                            out_f.write(blob)
                            rpos += len(blob)
                            remaining -= len(blob)
                except OSError as exc:
                    raise RuntimeError(f"Failed writing '{dest}': {exc}") from exc

                if validate and not _validate_carve(dest, ftype):
                    rejected += 1
                    try:
                        dest.unlink()
                    except OSError as exc:
                        raise RuntimeError(
                            f"Failed removing rejected file '{dest}': {exc}"
                        ) from exc
                    recovered -= 1
                    continue
                counts[ftype] += 1

            tail = buf[-overlap:] if overlap > 0 else b""
            pos += len(data)

            if progress_callback:
                pct = int(((pos - start) / span) * 100) if span > 0 else 100
                pct = max(0, min(100, pct))
                if pct != last_pct:
                    progress_callback(pct)
                    last_pct = pct

        if progress_callback:
            progress_callback(100)

        parts = [f"{t.upper()}: {counts[t]}" for t in selected if counts[t] > 0]
        detail = ", ".join(parts) if parts else "none"
        summary = (
            f"Recovered {sum(counts.values())} files ({detail}) to {output_dir}"
        )
        if rejected:
            summary += f" — {rejected} candidates rejected by validation."
        return summary
