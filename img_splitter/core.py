#!/usr/bin/env python3
"""
image_splitter.py
=================

Split grid images / sprite sheets into individual object cut-outs.

Given a sheet — a 3x3 icon grid, a bordered grid with drawn divider lines, or a
page of tree/grass silhouettes — this tool finds every object and saves each as
its own PNG, named ``<prefix>_01.png``, ``<prefix>_02.png`` ... in a natural
reading order (top-to-bottom, left-to-right).

What's smart about it
---------------------
* It auto-detects **drawn grid lines** (the thin black borders between cells).
  When it finds them, it cuts one clean piece per cell — the divider lines are
  stripped out and small decorative dots stay together with their cell instead
  of becoming their own junk files. (This is the common failure mode: without
  it, the connected border lines merge into one giant "whole grid" cut-out and
  stray dots pop out as tiny separate images.)
* No lines? It falls back to connected-component detection, best for loose
  sprite sheets where objects are separated by empty space.

Modes
-----
auto  (default)
    Detect drawn grid lines -> cut per cell. Otherwise detect each object by
    connected components. Handles bordered grids AND loose sprite sheets.
grid
    Slice into a ROWS x COLS grid, then trim each cell to its content. If you
    omit --rows/--cols it will try to infer them from the gutters. Divider
    lines are stripped automatically.

Backgrounds
-----------
Works on white, black, light (baked "transparent" checkerboard) or truly
transparent backgrounds. Foreground is decided by how far each pixel differs
from the detected background colour (``--bg-tolerance``), so light checker
tiles and faint watermarks are ignored.

Input / output
--------------
* INPUT may be a single image file **or** a folder (optionally recursive).
* Each source image gets its own sub-folder in the export folder (``--flat``
  turns that off). Output is always PNG, with a background margin kept around
  each cut-out (``--margin``).

Usage
-----
    # smart auto-split (detects a bordered grid or loose objects)
    python image_splitter.py sheet.png --prefix icon

    # force a fixed 3x3 grid
    python image_splitter.py icons.png --mode grid --rows 3 --cols 3

    # a whole folder into ./cutouts
    python image_splitter.py ./sheets -o ./cutouts

Dependencies
------------
    pip install pillow numpy scipy
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
from dataclasses import dataclass, field
from math import hypot
from pathlib import Path
from types import SimpleNamespace
from typing import Dict, FrozenSet, List, Optional, Sequence, Tuple, Union

import numpy as np
from PIL import Image
from scipy import ndimage

# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".gif"}
ALPHA_CUTOFF = 8  # alpha <= this is treated as fully transparent (background)

log = logging.getLogger("image_splitter")


# --------------------------------------------------------------------------- #
# Data model
# --------------------------------------------------------------------------- #

@dataclass
class Component:
    """A detected object: bounding box plus the label(s) that make it up."""
    label: int
    x0: int
    y0: int
    x1: int  # exclusive
    y1: int  # exclusive
    area: int
    members: Optional[FrozenSet[int]] = None  # None -> just {label}

    @property
    def w(self) -> int:
        return self.x1 - self.x0

    @property
    def h(self) -> int:
        return self.y1 - self.y0

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2.0

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2.0

    def label_set(self) -> FrozenSet[int]:
        return self.members if self.members is not None else frozenset({self.label})


# --------------------------------------------------------------------------- #
# Colour / mask helpers
# --------------------------------------------------------------------------- #

def parse_color(value: str) -> Tuple[int, int, int]:
    """Parse 'white', 'black', '#RRGGBB' or 'R,G,B' into an (r,g,b) tuple."""
    v = value.strip().lower()
    named = {"white": (255, 255, 255), "black": (0, 0, 0),
             "red": (255, 0, 0), "green": (0, 128, 0), "blue": (0, 0, 255)}
    if v in named:
        return named[v]
    if v.startswith("#") and len(v) == 7:
        return tuple(int(v[i:i + 2], 16) for i in (1, 3, 5))  # type: ignore[return-value]
    if "," in v:
        parts = [int(p) for p in v.split(",")]
        if len(parts) == 3:
            return tuple(parts)  # type: ignore[return-value]
    raise argparse.ArgumentTypeError(f"invalid colour: {value!r}")


def detect_bg_color(rgb: np.ndarray) -> np.ndarray:
    """
    Estimate the background colour as the most common colour in the image.

    This is robust to drawn frames/borders that hug the image edge (which fool
    a border-pixel heuristic into thinking the background is the frame colour).
    The image is downsampled and colours are quantised before taking the mode.
    """
    h, w = rgb.shape[:2]
    step = max(1, h // 256, w // 256)
    small = rgb[::step, ::step]
    quant = (small.astype(np.int32) // 16) * 16
    vals, counts = np.unique(quant.reshape(-1, 3), axis=0, return_counts=True)
    return vals[counts.argmax()].astype(float)


def build_foreground_mask(rgba: np.ndarray, bg: str, tolerance: int) -> np.ndarray:
    """
    Boolean mask (H, W): True where a pixel belongs to ink (an object or a
    drawn line). A pixel is foreground when its mean per-channel difference
    from the background exceeds ``tolerance`` (0-255). Transparent pixels are
    always background.
    """
    alpha = rgba[..., 3]
    rgb = rgba[..., :3].astype(np.int16)

    has_alpha = alpha.min() < 250
    if bg == "transparent" or (bg == "auto" and has_alpha):
        return alpha > ALPHA_CUTOFF

    if bg == "white":
        bg_color = np.array([255, 255, 255])
    elif bg == "black":
        bg_color = np.array([0, 0, 0])
    else:  # auto
        bg_color = detect_bg_color(rgb)

    diff = np.abs(rgb - bg_color).mean(axis=2)
    mask = diff > tolerance
    mask &= alpha > ALPHA_CUTOFF
    return mask


# --------------------------------------------------------------------------- #
# Adaptive cell detection  (the smart part)
# --------------------------------------------------------------------------- #

def _mask_bbox(mask):
    """Bounding box (x0, y0, x1, y1) of all foreground; None if empty."""
    ys, xs = np.where(mask)
    if xs.size == 0:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def _runs(flags):
    """Yield (start, end) runs of True in a boolean 1-D array."""
    out, i, n = [], 0, len(flags)
    while i < n:
        if flags[i]:
            j = i
            while j < n and flags[j]:
                j += 1
            out.append((i, j))
            i = j
        else:
            i += 1
    return out


def _split_axis(coverage, size, *, line_span, max_thick, min_cell):
    """
    Split one axis into content bands separated by *drawn ink lines*: thin runs
    (<= max_thick) where coverage is very high (>= line_span) — a line spanning
    almost the whole span. The outer frame counts too, so frame ink never leaks
    into a cell. Whitespace gaps are deliberately NOT used here (they're noisy
    and would over/under-split loose sheets); those go through connected
    components instead.

    Returns (content_bands, ink_line_ranges).
    """
    ink = [(s, e) for s, e in _runs(coverage >= line_span) if e - s <= max_thick]
    sep = np.zeros(size, dtype=bool)
    for s, e in ink:
        sep[s:e] = True
    bands = [(s, e) for s, e in _runs(~sep) if e - s >= min_cell]
    return bands, ink


def detect_grid(mask, cfg):
    """
    Detect a grid of cells and return (cell_boxes, ink_line_mask), cells in
    reading order — or None if the sheet isn't a grid.

    Handles drawn grids with regular OR irregular column counts per row: it
    finds full-width horizontal lines first (row bands), then the vertical
    lines *within each row band* separately, so each row may have its own
    number of columns. Detection runs inside the foreground bounding box so
    margins (or a frame at the very edge) don't matter. Returns None when there
    is no interior divider (a loose sheet or a single object), letting the
    caller fall back to connected components.
    """
    line_span = getattr(cfg, "grid_min_span", 0.85)
    max_thick_frac = getattr(cfg, "grid_line_thick", 0.02)
    min_cell_frac = min(getattr(cfg, "grid_min_cell", 0.03), 0.03)

    bb = _mask_bbox(mask)
    if bb is None:
        return None
    bx0, by0, bx1, by1 = bb
    sub = mask[by0:by1, bx0:bx1]
    hs, ws = sub.shape

    row_bands, h_ink = _split_axis(
        sub.mean(axis=1), hs,
        line_span=line_span,
        max_thick=max(3, int(hs * max_thick_frac)),
        min_cell=max(4, int(hs * min_cell_frac)),
    )
    if not row_bands:
        return None
    h_interior = any(s > 2 and e < hs - 2 for s, e in h_ink)

    cells = []
    ink_mask = np.zeros_like(mask)
    v_interior = False
    for ry0, ry1 in row_bands:
        band = sub[ry0:ry1, :]
        col_bands, v_ink = _split_axis(
            band.mean(axis=0), ws,
            line_span=line_span,
            max_thick=max(3, int(ws * max_thick_frac)),
            min_cell=max(4, int(ws * min_cell_frac)),
        )
        if any(s > 2 and e < ws - 2 for s, e in v_ink):
            v_interior = True
        for cx0, cx1 in col_bands:
            cells.append((bx0 + cx0, by0 + ry0, bx0 + cx1, by0 + ry1))
        for s, e in v_ink:
            ink_mask[by0 + ry0:by0 + ry1, bx0 + s:bx0 + e] = True
    for s, e in h_ink:
        ink_mask[by0 + s:by0 + e, bx0:bx1] = True

    if not (h_interior or v_interior) or len(cells) < 2:
        return None  # no real divider -> caller uses connected components
    return cells, ink_mask


def infer_grid_shape(
    mask: np.ndarray, min_content_frac: float = 0.04, min_gap_frac: float = 0.008
) -> Tuple[int, int]:
    """
    Guess (rows, cols) for a whitespace-separated grid by counting content
    bands split by gutters wider than ``min_gap_frac``. Returns (0, 0) if it
    can't tell.
    """
    def count(cov: np.ndarray, size: int) -> int:
        present = cov > 1e-3
        runs: List[List[int]] = []
        i, n = 0, size
        while i < n:
            if present[i]:
                j = i
                while j < n and present[j]:
                    j += 1
                runs.append([i, j])
                i = j
            else:
                i += 1
        min_gap = int(size * min_gap_frac)
        merged: List[List[int]] = []
        for r in runs:
            if merged and r[0] - merged[-1][1] < min_gap:
                merged[-1][1] = r[1]
            else:
                merged.append(list(r))
        min_content = int(size * min_content_frac)
        return sum(1 for a, b in merged if b - a >= min_content)

    h, w = mask.shape
    return count(mask.mean(axis=1), h), count(mask.mean(axis=0), w)


# --------------------------------------------------------------------------- #
# Cell / grid extraction
# --------------------------------------------------------------------------- #

def _trim_to_content(
    sub: np.ndarray, sub_mask: np.ndarray, margin: int
) -> Optional[np.ndarray]:
    if int(sub_mask.sum()) == 0:
        return None
    ys, xs = np.where(sub_mask)
    y0 = max(0, ys.min() - margin)
    y1 = min(sub.shape[0], ys.max() + 1 + margin)
    x0 = max(0, xs.min() - margin)
    x1 = min(sub.shape[1], xs.max() + 1 + margin)
    return sub[y0:y1, x0:x1].copy()


def split_cells(
    rgba: np.ndarray,
    mask: np.ndarray,
    cells: List[Tuple[int, int, int, int]],
    margin: int,
    min_area: int,
) -> List[np.ndarray]:
    """One trimmed cut-out per cell box (margin clamped inside the cell)."""
    out: List[np.ndarray] = []
    for x0, y0, x1, y1 in cells:
        sub = rgba[y0:y1, x0:x1]
        sm = mask[y0:y1, x0:x1]
        if int(sm.sum()) < min_area:
            continue
        crop = _trim_to_content(sub, sm, margin)
        if crop is not None:
            out.append(crop)
    return out


def split_grid(
    rgba: np.ndarray,
    mask: np.ndarray,
    rows: int,
    cols: int,
    margin: int,
    trim: bool,
    min_area: int,
) -> List[np.ndarray]:
    """Slice into ROWS x COLS equal cells; trim each to content."""
    h, w = rgba.shape[:2]
    ch, cw = h / rows, w / cols
    cells: List[Tuple[int, int, int, int]] = [
        (int(round(c * cw)), int(round(r * ch)),
         int(round((c + 1) * cw)), int(round((r + 1) * ch)))
        for r in range(rows) for c in range(cols)
    ]
    if not trim:
        out = []
        for x0, y0, x1, y1 in cells:
            if int(mask[y0:y1, x0:x1].sum()) >= min_area:
                out.append(rgba[y0:y1, x0:x1].copy())
        return out
    return split_cells(rgba, mask, cells, margin, min_area)


# --------------------------------------------------------------------------- #
# Connected-component extraction (loose sprite sheets)
# --------------------------------------------------------------------------- #

def label_objects(
    mask: np.ndarray, gap: int, min_area: int
) -> Tuple[np.ndarray, List[Component]]:
    """Label 8-connected objects; ``gap`` closes small holes/joins first."""
    work = mask
    if gap and gap > 1:
        work = ndimage.binary_closing(
            mask, structure=np.ones((gap, gap), bool), border_value=0
        )
    structure = ndimage.generate_binary_structure(2, 2)
    labels, n = ndimage.label(work, structure=structure)
    if n == 0:
        return labels, []

    counts = np.bincount(labels.ravel())
    comps: List[Component] = []
    for idx, sl in enumerate(ndimage.find_objects(labels), start=1):
        if sl is None:
            continue
        area = int(counts[idx])
        if area < min_area:
            continue
        ys, xs = sl
        comps.append(Component(idx, xs.start, ys.start, xs.stop, ys.stop, area))
    return labels, comps


def _bbox_gap(a: Component, b: Component) -> float:
    dx = max(0, a.x0 - b.x1, b.x0 - a.x1)
    dy = max(0, a.y0 - b.y1, b.y0 - a.y1)
    return hypot(dx, dy)


def absorb_small(
    comps: List[Component], big_frac: float = 0.12, dist_frac: float = 0.6
) -> List[Component]:
    """
    Fold small stray bits (dots, flecks) into the nearest big object when
    they're close; drop them when they're off on their own. Prevents dot-only
    cut-outs in loose sheets. Big = area >= big_frac * largest area.
    """
    if len(comps) < 2:
        return comps
    areas = [c.area for c in comps]
    thresh = big_frac * max(areas)
    bigs = [c for c in comps if c.area >= thresh]
    smalls = [c for c in comps if c.area < thresh]
    if not bigs or not smalls:
        return comps

    dims = sorted(max(b.w, b.h) for b in bigs)
    max_dist = dist_frac * dims[len(dims) // 2]

    acc: Dict[int, dict] = {
        b.label: dict(x0=b.x0, y0=b.y0, x1=b.x1, y1=b.y1,
                      area=b.area, members={b.label})
        for b in bigs
    }
    for s in smalls:
        best, best_d = None, None
        for b in bigs:
            d = _bbox_gap(s, b)
            if best_d is None or d < best_d:
                best, best_d = b, d
        if best is not None and best_d is not None and best_d <= max_dist:
            a = acc[best.label]
            a["x0"], a["y0"] = min(a["x0"], s.x0), min(a["y0"], s.y0)
            a["x1"], a["y1"] = max(a["x1"], s.x1), max(a["y1"], s.y1)
            a["area"] += s.area
            a["members"].update(s.label_set())
        # else: drop the stray speck

    return [
        Component(b.label, a["x0"], a["y0"], a["x1"], a["y1"],
                  a["area"], frozenset(a["members"]))
        for b in bigs for a in (acc[b.label],)
    ]


def sort_reading_order(
    comps: Sequence[Component], row_tol: Optional[float] = None
) -> List[Component]:
    """Order top-to-bottom, then left-to-right within each row."""
    if not comps:
        return []
    if row_tol is None:
        med_h = float(np.median([c.h for c in comps]))
        row_tol = max(8.0, 0.6 * med_h)

    rows: List[List[Component]] = []
    for c in sorted(comps, key=lambda c: c.cy):
        for row in rows:
            if abs(row[0].cy - c.cy) <= row_tol:
                row.append(c)
                break
        else:
            rows.append([c])

    ordered: List[Component] = []
    for row in sorted(rows, key=lambda r: min(cc.cy for cc in r)):
        ordered.extend(sorted(row, key=lambda cc: cc.cx))
    return ordered


def crop_component(
    rgba: np.ndarray,
    labels: np.ndarray,
    comp: Component,
    margin: int,
    isolate: bool,
    pad_color: Tuple[int, int, int],
    keep_alpha: bool,
) -> np.ndarray:
    """Crop a component's bbox (+ margin); optionally erase other objects."""
    h, w = rgba.shape[:2]
    x0 = max(0, comp.x0 - margin)
    y0 = max(0, comp.y0 - margin)
    x1 = min(w, comp.x1 + margin)
    y1 = min(h, comp.y1 + margin)
    crop = rgba[y0:y1, x0:x1].copy()

    if isolate:
        members = list(comp.label_set())
        keep = np.isin(labels[y0:y1, x0:x1], members)
        if keep_alpha:
            crop[..., 3] = np.where(keep, crop[..., 3], 0)
        else:
            crop[~keep, :3] = pad_color
            crop[~keep, 3] = 255
    return crop


# --------------------------------------------------------------------------- #
# Saving
# --------------------------------------------------------------------------- #

def save_crop(
    arr: np.ndarray, path: Path, flatten: bool, pad_color: Tuple[int, int, int]
) -> None:
    im = Image.fromarray(arr, "RGBA")
    if flatten:
        bg = Image.new("RGBA", im.size, (*pad_color, 255))
        im = Image.alpha_composite(bg, im).convert("RGB")
    elif arr[..., 3].min() == 255:
        im = im.convert("RGB")  # fully opaque -> smaller file
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path)


# --------------------------------------------------------------------------- #
# Per-image pipeline
# --------------------------------------------------------------------------- #

def slugify(name: str) -> str:
    s = re.sub(r"[^\w\-]+", "_", name, flags=re.UNICODE).strip("_")
    return s or "obj"


def resolve_min_area(user_value: int, h: int, w: int) -> int:
    if user_value >= 0:
        return user_value
    return max(60, int(h * w * 8e-5))


def _extract_crops(
    rgba: np.ndarray, mask: np.ndarray, cfg: SimpleNamespace, min_area: int
) -> List[np.ndarray]:
    """Return the list of cut-out arrays for one image, per the chosen mode."""
    grid = None if cfg.no_auto_grid else detect_grid(mask, cfg)

    if cfg.mode == "grid":
        if cfg.rows and cfg.cols:
            # honour the explicit shape; strip genuine divider lines first
            clean = mask
            if grid is not None and not cfg.keep_lines:
                clean = mask & ~grid[1]
            return split_grid(rgba, clean, cfg.rows, cfg.cols, cfg.margin,
                              trim=not cfg.no_trim, min_area=min_area)
        if grid is not None:  # drawn grid -> cut exactly on the lines
            cells, line_mask = grid
            clean = mask & ~line_mask
            log.info("detected grid: %d cells", len(cells))
            return split_cells(rgba, clean, cells, cfg.margin, min_area)
        rows, cols = infer_grid_shape(mask)  # borderless: infer from raw mask
        if not (rows and cols):
            log.error("grid mode: could not infer rows/cols — pass --rows/--cols")
            return []
        log.info("inferred %dx%d grid", rows, cols)
        return split_grid(rgba, mask, rows, cols, cfg.margin,
                          trim=not cfg.no_trim, min_area=min_area)

    # ---- auto ----
    if grid is not None:
        cells, line_mask = grid
        clean = mask & ~line_mask
        log.info("detected grid: %d cells", len(cells))
        return split_cells(rgba, clean, cells, cfg.margin, min_area)

    labels, comps = label_objects(mask, cfg.gap, min_area)
    if cfg.absorb_dots:
        comps = absorb_small(comps)
    comps = sort_reading_order(comps, cfg.row_tol)
    return [
        crop_component(rgba, labels, c, cfg.margin, cfg.isolate,
                       cfg.pad_color, keep_alpha=not cfg.flatten)
        for c in comps
    ]


def process_image(path: Path, out_root: Path, cfg: SimpleNamespace) -> int:
    """Split one image; return the number of cut-outs written."""
    try:
        img = Image.open(path)
        img.load()
    except Exception as exc:  # noqa: BLE001
        log.error("cannot open %s: %s", path, exc)
        return 0

    rgba = np.array(img.convert("RGBA"))
    h, w = rgba.shape[:2]
    mask = build_foreground_mask(rgba, cfg.bg, cfg.bg_tolerance)
    min_area = resolve_min_area(cfg.min_area, h, w)

    crops = _extract_crops(rgba, mask, cfg, min_area)
    if not crops:
        log.warning("no objects found in %s (try --bg-tolerance / --min-area / "
                    "--mode grid)", path.name)
        return 0

    prefix = cfg.prefix or slugify(path.stem)
    dest = out_root if cfg.flat else out_root / slugify(path.stem)
    pad = max(2, len(str(len(crops))))
    for i, crop in enumerate(crops, start=1):
        save_crop(crop, dest / f"{prefix}_{i:0{pad}d}.png",
                  flatten=cfg.flatten, pad_color=cfg.pad_color)

    log.info("%s -> %d objects  (%s)", path.name, len(crops), dest)
    return len(crops)


# --------------------------------------------------------------------------- #
# Programmatic API
# --------------------------------------------------------------------------- #

def split(
    input: Union[str, Path],
    output: Union[str, Path] = "cutouts",
    *,
    mode: str = "auto",
    prefix: Optional[str] = None,
    rows: int = 0,
    cols: int = 0,
    margin: int = 12,
    bg_tolerance: int = 96,
    bg: str = "auto",
    min_area: int = -1,
    gap: int = 7,
    row_tol: Optional[float] = None,
    isolate: bool = False,
    flatten: bool = False,
    pad_color: Tuple[int, int, int] = (255, 255, 255),
    no_trim: bool = False,
    flat: bool = False,
    recursive: bool = False,
    # smart-grid controls
    no_auto_grid: bool = False,
    keep_lines: bool = False,
    absorb_dots: bool = False,
    grid_min_span: float = 0.85,
    grid_line_thick: float = 0.02,
    grid_min_cell: float = 0.08,
    verbose: bool = False,
) -> int:
    """
    Split an image file — or every image in a folder — into individual PNGs.

    Importable wrapper around the CLI; every argument mirrors a flag.

        from image_splitter import split
        split("sheet.png", "cutouts", prefix="icon")

    Returns the total number of cut-outs written.
    """
    if verbose and not logging.getLogger().handlers:
        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    cfg = SimpleNamespace(
        mode=mode, prefix=prefix, rows=rows, cols=cols, margin=margin,
        bg_tolerance=bg_tolerance, bg=bg, min_area=min_area, gap=gap,
        row_tol=row_tol, isolate=isolate, flatten=flatten, pad_color=pad_color,
        no_trim=no_trim, flat=flat, recursive=recursive,
        no_auto_grid=no_auto_grid, keep_lines=keep_lines, absorb_dots=absorb_dots,
        grid_min_span=grid_min_span, grid_line_thick=grid_line_thick,
        grid_min_cell=grid_min_cell,
    )

    out_root = Path(output)
    out_root.mkdir(parents=True, exist_ok=True)

    total = 0
    for p in gather_inputs(Path(input), recursive):
        total += process_image(p, out_root, cfg)
    return total


# --------------------------------------------------------------------------- #
# Input discovery + CLI
# --------------------------------------------------------------------------- #

def gather_inputs(input_path: Path, recursive: bool) -> List[Path]:
    if input_path.is_file():
        return [input_path]
    if input_path.is_dir():
        it = input_path.rglob("*") if recursive else input_path.glob("*")
        return sorted(p for p in it if p.suffix.lower() in IMAGE_EXTS)
    raise FileNotFoundError(f"no such file or folder: {input_path}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="image_splitter",
        description="Split grid images / sprite sheets into individual PNG cut-outs.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument("input", type=Path, help="image file OR folder of images")
    p.add_argument("-o", "--output", type=Path, default=Path("cutouts"),
                   help="export folder")
    p.add_argument("--prefix", default=None,
                   help="filename prefix, e.g. 'tree' -> tree_01.png "
                        "(default: source filename)")

    p.add_argument("--mode", choices=["auto", "grid"], default="auto",
                   help="auto = detect grid lines else objects; grid = fixed cells")
    p.add_argument("--rows", type=int, default=0, help="grid rows (grid mode)")
    p.add_argument("--cols", type=int, default=0, help="grid cols (grid mode)")

    p.add_argument("--margin", type=int, default=12,
                   help="pixels of background kept around each object")
    p.add_argument("-t", "--bg-tolerance", type=int, default=96,
                   help="0-255; how far a pixel must differ from the background "
                        "to count as ink")
    p.add_argument("--bg", choices=["auto", "white", "black", "transparent"],
                   default="auto", help="background type")
    p.add_argument("--min-area", type=int, default=-1,
                   help="ignore objects smaller than N px (-1 = auto)")
    p.add_argument("--gap", type=int, default=7,
                   help="auto mode: merge parts within ~this many px")
    p.add_argument("--row-tol", type=float, default=None,
                   help="auto mode: vertical tolerance for row grouping")

    grp = p.add_argument_group("smart grid")
    grp.add_argument("--no-auto-grid", action="store_true",
                     help="auto mode: do NOT auto-detect drawn grid lines")
    grp.add_argument("--keep-lines", action="store_true",
                     help="do not strip detected divider lines")
    grp.add_argument("--absorb-dots", action="store_true",
                     help="auto mode (no grid): fold stray dots/flecks into the "
                          "nearest object instead of exporting them separately")
    grp.add_argument("--grid-min-span", type=float, default=0.85,
                     help="fraction of width/height a divider line must span")
    grp.add_argument("--grid-line-thick", type=float, default=0.02,
                     help="max divider-line thickness as a fraction of the image")
    grp.add_argument("--grid-min-cell", type=float, default=0.08,
                     help="min cell size as a fraction of the image")

    grp2 = p.add_argument_group("output shaping")
    grp2.add_argument("--isolate", action="store_true",
                      help="auto mode: erase other overlapping objects from a crop")
    grp2.add_argument("--flatten", action="store_true",
                      help="paste each cut-out on a solid --pad-color")
    grp2.add_argument("--pad-color", type=parse_color, default=(255, 255, 255),
                      help="fill colour for --flatten / --isolate")
    grp2.add_argument("--no-trim", action="store_true",
                      help="grid mode: keep full cells instead of trimming")

    p.add_argument("--flat", action="store_true",
                   help="write all cut-outs directly in the export folder")
    p.add_argument("-r", "--recursive", action="store_true",
                   help="recurse into sub-folders")
    p.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(message)s",
    )

    try:
        inputs = gather_inputs(args.input, args.recursive)
    except FileNotFoundError as exc:
        log.error("%s", exc)
        return 2
    if not inputs:
        log.error("no images found under %s", args.input)
        return 1

    args.output.mkdir(parents=True, exist_ok=True)
    log.info("splitting %d image(s) -> %s  [mode=%s]",
             len(inputs), args.output, args.mode)

    total = sum(process_image(p, args.output, args) for p in inputs)
    log.info("done: %d cut-out(s) from %d image(s)", total, len(inputs))
    return 0 if total else 1


if __name__ == "__main__":
    sys.exit(main())