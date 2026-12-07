#!/usr/bin/env python3
"""
icon_creator.py — Create ICO / ICNS / PNG icon sets from any image.

Production-level, class-based, config-driven. Designed to plug directly
into a PyQt5 worker shell (progress_callback / log_callback / cancel_check
injection) or run standalone from the command line.

Usage (library):
    from icon_creator import IconCreator, IconConfig

    creator = IconCreator(IconConfig(formats=("ico", "icns", "png")))
    result = creator.create("logo.jpg", "out/")
    print(result.summary())

Usage (CLI):
    python icon_creator.py logo.jpg -o out/ --formats ico icns
    python icon_creator.py logo.jpg --crop-box 100 50 900 850

Dependencies:
    pip install pillow icnsutil
    (icnsutil is only required when generating .icns)
"""

from __future__ import annotations

import io
import logging
import os
import sys
from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence, Tuple

from PIL import Image, ImageOps

# icnsutil is optional: only needed for .icns output. Guarded import so the
# module still loads on machines where it is missing or its install is broken.
try:
    import icnsutil  # type: ignore
    _HAS_ICNSUTIL = True
except Exception:  # pragma: no cover - broken installs raise odd errors
    icnsutil = None  # type: ignore
    _HAS_ICNSUTIL = False

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[int], None]
LogCallback = Callable[[str], None]
CancelCheck = Callable[[], bool]


# --------------------------------------------------------------------------- #
# Exceptions
# --------------------------------------------------------------------------- #

class IconCreatorError(Exception):
    """Base error for this module."""


class InputError(IconCreatorError):
    """Bad input path, unreadable image, invalid crop box, etc."""


class OutputError(IconCreatorError):
    """Output folder missing, file exists and overwrite=False, write failure."""


class DependencyError(IconCreatorError):
    """A required optional dependency (icnsutil) is unavailable."""


class CancelledError(IconCreatorError):
    """Raised when cancel_check() returns True mid-run."""


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #

# Apple ICNS type keys -> pixel size (PNG-payload keys, modern format)
DEFAULT_ICNS_SPECS: Tuple[Tuple[str, int], ...] = (
    ("icp4", 16),
    ("icp5", 32),
    ("ic07", 128),
    ("ic08", 256),
    ("ic09", 512),
    ("ic10", 1024),
)

DEFAULT_ICO_SIZES: Tuple[int, ...] = (16, 24, 32, 48, 64, 128, 256)

DEFAULT_PNG_SIZES: Tuple[int, ...] = (16, 32, 64, 128, 256, 512, 1024)


@dataclass
class IconConfig:
    """All knobs for icon generation.

    Attributes:
        formats:        Which outputs to produce. Any of "ico", "icns", "png".
        ico_sizes:      Pixel sizes embedded in the .ico (max 256 per spec).
        icns_specs:     (icns_type_key, size) pairs for the .icns.
        png_sizes:      Sizes for standalone PNG export ("name_256.png", ...).
        crop:           "center" (auto center square), "box" (use crop_box),
                        or "none" (pad to square with transparency).
        crop_box:       (left, top, right, bottom) in source pixels; required
                        when crop == "box".
        resample:       PIL resampling filter.
        overwrite:      If False, refuse to clobber existing output files.
        allow_upscale:  If False, sizes larger than the source square are
                        skipped (with a warning) instead of upscaled.
        base_name:      Override output file stem; defaults to source stem.
        strict_icns:    If True, missing icnsutil raises DependencyError;
                        if False, .icns is skipped with a warning.
    """
    formats: Sequence[str] = ("ico", "icns")
    ico_sizes: Sequence[int] = DEFAULT_ICO_SIZES
    icns_specs: Sequence[Tuple[str, int]] = DEFAULT_ICNS_SPECS
    png_sizes: Sequence[int] = DEFAULT_PNG_SIZES
    crop: str = "center"                      # "center" | "box" | "none"
    crop_box: Optional[Tuple[int, int, int, int]] = None
    resample: int = Image.LANCZOS
    overwrite: bool = True
    allow_upscale: bool = True
    base_name: Optional[str] = None
    strict_icns: bool = False

    def __post_init__(self) -> None:
        # Normalize formats so config mistakes can't silently drop a format:
        # accepts ("ico","icns"), ["ICO", "Icns"], "ico icns", "ico,icns",
        # or a single "ico". Always ends up a lowercase tuple.
        f = self.formats
        if isinstance(f, str):
            f = f.replace(",", " ").split()
        self.formats = tuple(str(x).strip().lower() for x in f if str(x).strip())

    def validate(self) -> None:
        valid_formats = {"ico", "icns", "png"}
        bad = set(self.formats) - valid_formats
        if bad:
            raise InputError(f"Unknown format(s): {sorted(bad)}; "
                             f"valid: {sorted(valid_formats)}")
        if not self.formats:
            raise InputError("config.formats is empty; nothing to generate")
        if self.crop not in ("center", "box", "none"):
            raise InputError(f"Invalid crop mode: {self.crop!r}")
        if self.crop == "box" and (
            self.crop_box is None or len(self.crop_box) != 4
        ):
            raise InputError("crop='box' requires crop_box=(l, t, r, b)")
        if "ico" in self.formats:
            oversized = [s for s in self.ico_sizes if s > 256]
            if oversized:
                raise InputError(f".ico sizes must be <= 256, got {oversized}")


# --------------------------------------------------------------------------- #
# Result
# --------------------------------------------------------------------------- #

@dataclass
class IconResult:
    """What was produced. `files` maps format name -> list of paths."""
    source: str = ""
    output_folder: str = ""
    files: dict = field(default_factory=dict)      # {"ico": [...], ...}
    warnings: list = field(default_factory=list)
    square_size: int = 0                           # side length after crop

    def all_paths(self) -> list:
        return [p for paths in self.files.values() for p in paths]

    def summary(self) -> str:
        lines = [f"Source: {self.source} (square {self.square_size}px)",
                 f"Output: {self.output_folder}"]
        for fmt, paths in self.files.items():
            for p in paths:
                try:
                    size = f"{os.path.getsize(p):,} bytes"
                except OSError:
                    size = "size unknown"
                lines.append(f"  [{fmt}] {os.path.basename(p)}  ({size})")
        for w in self.warnings:
            lines.append(f"  ⚠ {w}")
        return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Core
# --------------------------------------------------------------------------- #

class IconCreator:
    """Generate ICO / ICNS / PNG icon sets from a source image.

    Reusable: one instance can process many images. Thread-friendly in the
    usual worker pattern (no shared mutable state across create() calls).

    Callbacks (all optional, matching the ui_style_shell injection pattern):
        progress_callback(pct: int)  -> UI progress, 0..100
        log_callback(msg: str)       -> UI log lines
        cancel_check() -> bool       -> return True to abort (CancelledError)
    """

    def __init__(
        self,
        config: Optional[IconConfig] = None,
        progress_callback: Optional[ProgressCallback] = None,
        log_callback: Optional[LogCallback] = None,
        cancel_check: Optional[CancelCheck] = None,
    ):
        self.config = config or IconConfig()
        self.config.validate()
        self._progress = progress_callback
        self._log_cb = log_callback
        self._cancel = cancel_check

    # -- callback plumbing -------------------------------------------------- #

    def _report(self, pct: int) -> None:
        if self._progress:
            try:
                self._progress(int(pct))
            except Exception:
                logger.debug("progress_callback raised", exc_info=True)

    def _log(self, msg: str) -> None:
        logger.info(msg)
        if self._log_cb:
            try:
                self._log_cb(msg)
            except Exception:
                logger.debug("log_callback raised", exc_info=True)

    def _check_cancel(self) -> None:
        if self._cancel and self._cancel():
            raise CancelledError("Icon generation cancelled by user")

    # -- public API --------------------------------------------------------- #

    def create(self, image_path: str, output_folder: str) -> IconResult:
        """Generate icons for one image. Returns an IconResult."""
        cfg = self.config
        self._report(2)

        # ---- validate I/O ---- #
        if not os.path.isfile(image_path):
            raise InputError(f"Image not found: {image_path}")
        os.makedirs(output_folder, exist_ok=True)
        if not os.path.isdir(output_folder):
            raise OutputError(f"Cannot create output folder: {output_folder}")

        result = IconResult(source=image_path, output_folder=output_folder)

        # ---- load + normalize ---- #
        square = self._load_square(image_path, result)
        result.square_size = square.size[0]
        self._log(f"Loaded {os.path.basename(image_path)}, "
                  f"square region {result.square_size}px")
        self._report(20)
        self._check_cancel()

        base = cfg.base_name or os.path.splitext(
            os.path.basename(image_path))[0]

        # ---- dispatch per format ---- #
        # Each writer is ISOLATED: if one format fails, the others are
        # still produced. Failures show up in result.warnings / summary().
        steps = [f for f in ("ico", "icns", "png") if f in cfg.formats]
        self._log(f"Formats requested: {', '.join(steps)}")
        writers = {"ico": self._write_ico, "icns": self._write_icns,
                   "png": self._write_pngs}
        span = 75 / max(len(steps), 1)
        pct = 20.0
        for fmt in steps:
            self._check_cancel()
            try:
                writers[fmt](square, output_folder, base, result)
            except CancelledError:
                raise
            except Exception as exc:
                result.warnings.append(f".{fmt} FAILED: {exc}")
                self._log(f"  ✗ .{fmt} failed: {exc}")
            pct += span
            self._report(pct)

        if not result.files:
            raise OutputError(
                "No files were produced; all formats failed. "
                f"Warnings: {result.warnings}")

        self._report(100)
        self._log("Done.")
        return result

    def create_batch(self, image_paths: Sequence[str],
                     output_folder: str) -> list:
        """Process several images; returns list of IconResult.

        A failure on one image is recorded as a warning-only IconResult and
        the batch continues.
        """
        results = []
        total = max(len(image_paths), 1)
        for i, path in enumerate(image_paths):
            self._check_cancel()
            self._log(f"[{i + 1}/{total}] {os.path.basename(path)}")
            try:
                results.append(self.create(path, output_folder))
            except CancelledError:
                raise
            except IconCreatorError as exc:
                failed = IconResult(source=path, output_folder=output_folder)
                failed.warnings.append(f"FAILED: {exc}")
                results.append(failed)
                self._log(f"  ✗ {exc}")
        return results

    # -- internals ---------------------------------------------------------- #

    def _load_square(self, image_path: str, result: IconResult) -> Image.Image:
        """Open, orient, convert to RGBA, and produce a square canvas."""
        cfg = self.config
        try:
            img = Image.open(image_path)
            img = ImageOps.exif_transpose(img)  # respect camera rotation
            img = img.convert("RGBA")
        except Exception as exc:
            raise InputError(f"Cannot read image {image_path!r}: {exc}") from exc

        w, h = img.size

        if cfg.crop == "box":
            l, t, r, b = cfg.crop_box  # type: ignore[misc]
            if not (0 <= l < r <= w and 0 <= t < b <= h):
                raise InputError(
                    f"crop_box {cfg.crop_box} out of bounds for {w}x{h} image")
            region = img.crop((l, t, r, b))
            # force square: center-crop the user box if it isn't square
            rw, rh = region.size
            if rw != rh:
                result.warnings.append(
                    f"crop_box was {rw}x{rh}; auto-squared to "
                    f"{min(rw, rh)}px")
                region = self._center_square(region)
            return region

        if cfg.crop == "none":
            # pad to square with transparent background
            side = max(w, h)
            canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
            canvas.paste(img, ((side - w) // 2, (side - h) // 2))
            return canvas

        return self._center_square(img)  # "center"

    @staticmethod
    def _center_square(img: Image.Image) -> Image.Image:
        w, h = img.size
        side = min(w, h)
        left = (w - side) // 2
        top = (h - side) // 2
        return img.crop((left, top, left + side, top + side))

    def _sizes_for(self, wanted: Sequence[int], square_side: int,
                   result: IconResult, label: str) -> list:
        """Apply the allow_upscale policy."""
        if self.config.allow_upscale:
            return list(wanted)
        kept = [s for s in wanted if s <= square_side]
        skipped = [s for s in wanted if s > square_side]
        if skipped:
            result.warnings.append(
                f"{label}: skipped upscaled sizes {skipped} "
                f"(source square is {square_side}px)")
        if not kept:
            raise InputError(
                f"{label}: source too small ({square_side}px) for all "
                f"requested sizes and allow_upscale=False")
        return kept

    def _check_overwrite(self, path: str) -> None:
        if not self.config.overwrite and os.path.exists(path):
            raise OutputError(
                f"File exists and overwrite=False: {path}")

    def _resize(self, square: Image.Image, size: int) -> Image.Image:
        return square.resize((size, size), self.config.resample)

    # -- writers ------------------------------------------------------------ #

    def _write_ico(self, square: Image.Image, folder: str,
                   base: str, result: IconResult) -> None:
        sizes = self._sizes_for(self.config.ico_sizes, square.size[0],
                                result, ".ico")
        path = os.path.join(folder, f"{base}.ico")
        self._check_overwrite(path)
        largest = self._resize(square, max(sizes))
        try:
            # Primary method: one image + sizes list (Pillow resizes each)
            largest.save(path, format="ICO",
                         sizes=[(s, s) for s in sorted(sizes)])
        except Exception as exc:
            # Fallback for Pillow versions where sizes= misbehaves:
            # pre-resize every frame ourselves and use append_images.
            self._log(f"  ICO primary save failed ({exc}); using fallback")
            frames = [self._resize(square, s) for s in sorted(sizes)]
            try:
                frames[-1].save(
                    path, format="ICO",
                    append_images=frames[:-1],
                    sizes=[(s, s) for s in sorted(sizes)])
            except Exception as exc2:
                raise OutputError(f"Failed writing {path}: {exc2}") from exc2
        # verify the file actually landed on disk and is non-empty
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            raise OutputError(f".ico was not written: {path}")
        result.files.setdefault("ico", []).append(path)
        self._log(f"  ✓ {base}.ico ({len(sizes)} sizes)")

    def _write_icns(self, square: Image.Image, folder: str,
                    base: str, result: IconResult) -> None:
        if not _HAS_ICNSUTIL:
            msg = ".icns skipped: icnsutil not installed (pip install icnsutil)"
            if self.config.strict_icns:
                raise DependencyError(msg)
            result.warnings.append(msg)
            self._log(f"  ⚠ {msg}")
            return
        specs = [(k, s) for k, s in self.config.icns_specs]
        side = square.size[0]
        if not self.config.allow_upscale:
            kept = [(k, s) for k, s in specs if s <= side]
            skipped = [s for _, s in specs if s > side]
            if skipped:
                result.warnings.append(
                    f".icns: skipped upscaled sizes {skipped}")
            specs = kept
        if not specs:
            raise InputError(".icns: no usable sizes for this source image")

        path = os.path.join(folder, f"{base}.icns")
        self._check_overwrite(path)
        icns = icnsutil.IcnsFile()
        for key, size in specs:
            self._check_cancel()
            buf = io.BytesIO()
            self._resize(square, size).save(buf, format="PNG")
            icns.add_media(key=key, data=buf.getvalue())
        try:
            icns.write(path)
        except OSError as exc:
            raise OutputError(f"Failed writing {path}: {exc}") from exc
        result.files.setdefault("icns", []).append(path)
        self._log(f"  ✓ {base}.icns ({len(specs)} sizes)")

    def _write_pngs(self, square: Image.Image, folder: str,
                    base: str, result: IconResult) -> None:
        sizes = self._sizes_for(self.config.png_sizes, square.size[0],
                                result, "png")
        for size in sizes:
            self._check_cancel()
            path = os.path.join(folder, f"{base}_{size}.png")
            self._check_overwrite(path)
            try:
                self._resize(square, size).save(path, format="PNG")
            except OSError as exc:
                raise OutputError(f"Failed writing {path}: {exc}") from exc
            result.files.setdefault("png", []).append(path)
        self._log(f"  ✓ {base}_<size>.png ({len(sizes)} files)")


# --------------------------------------------------------------------------- #
# Backwards-compatible functional API (drop-in for ui_style_shell configs)
# --------------------------------------------------------------------------- #

def create_icons(
    image_path: str,
    output_folder: str,
    formats: Sequence[str] = ("ico", "icns"),
    progress_callback: Optional[ProgressCallback] = None,
    log_callback: Optional[LogCallback] = None,
    cancel_check: Optional[CancelCheck] = None,
) -> str:
    """Functional wrapper. Returns a human-readable summary string."""
    creator = IconCreator(
        IconConfig(formats=formats),
        progress_callback=progress_callback,
        log_callback=log_callback,
        cancel_check=cancel_check,
    )
    return creator.create(image_path, output_folder).summary()


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def _build_cli():
    import argparse
    p = argparse.ArgumentParser(
        description="Create ICO / ICNS / PNG icons from an image.")
    p.add_argument("images", nargs="+", help="Source image file(s)")
    p.add_argument("-o", "--output", default=".", help="Output folder")
    p.add_argument("--formats", nargs="+", default=["ico", "icns"],
                   choices=["ico", "icns", "png"])
    p.add_argument("--crop", choices=["center", "box", "none"],
                   default="center")
    p.add_argument("--crop-box", nargs=4, type=int, metavar=("L", "T", "R", "B"))
    p.add_argument("--no-upscale", action="store_true",
                   help="Skip sizes larger than the source")
    p.add_argument("--no-overwrite", action="store_true")
    p.add_argument("--name", help="Output base name override")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    args = _build_cli().parse_args(argv)
    cfg = IconConfig(
        formats=tuple(args.formats),
        crop="box" if args.crop_box else args.crop,
        crop_box=tuple(args.crop_box) if args.crop_box else None,
        allow_upscale=not args.no_upscale,
        overwrite=not args.no_overwrite,
        base_name=args.name,
    )
    creator = IconCreator(cfg)
    try:
        results = creator.create_batch(args.images, args.output)
    except IconCreatorError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    for r in results:
        print(r.summary())
        print()
    return 0 if all("FAILED" not in " ".join(r.warnings) for r in results) else 2


if __name__ == "__main__":
    raise SystemExit(main())