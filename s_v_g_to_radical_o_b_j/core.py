# -*- coding: utf-8 -*-
"""
radial_array_obj.py

Turn one flat SVG shape into a radial array of VERTICAL standing panels,
each rotated around a shared vertical axis at its edge — like flower
petals, propeller blades, or birds arranged in a circle, each standing
upright and fanned out around a center point.

How it works:
    1. Parse the SVG into a filled 2D silhouette.
    2. Map it into a VERTICAL plane: SVG width -> radial direction
       (outward from the axis), SVG height -> world height (feet at
       ground level, top of the shape pointing up).
    3. Extrude that vertical panel by a thin thickness in the tangential
       direction (like a sheet of paper standing up).
    4. Shift the panel so its pivot edge sits on the vertical (Z) axis.
    5. Duplicate the panel `count` times, rotating each copy by
       360/count degrees around the vertical axis, and merge into one
       mesh — result: a radial fan of standing panels.
    6. Write the result as a single OBJ.

Batch mode:
    Point at a FOLDER and every .svg file found inside it — including
    any subfolders, auto-detected — is converted one by one into its
    own OBJ (same base filename, .obj extension), written into the
    output folder (subfolder structure is preserved).

Dependencies:
    pip install svgelements shapely mapbox_earcut numpy
"""

import uuid
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple, Union

import numpy as np
from svgelements import SVG
from shapely.geometry import Polygon
from shapely.geometry.polygon import orient
from shapely.affinity import affine_transform
from shapely.ops import unary_union
import mapbox_earcut as earcut


ProgressCallback = Optional[Callable[..., None]]

_VALID_PIVOTS = frozenset({"left", "right", "center"})


# --------------------------------------------------------------------------
# SVG -> silhouette geometry
# --------------------------------------------------------------------------
def _is_background_fill(fill) -> bool:
    if fill is None or str(fill).lower() in ("none", "transparent"):
        return True
    try:
        r, g, b = fill.red, fill.green, fill.blue
        return r > 245 and g > 245 and b > 245
    except Exception:
        return False


def _flatten_path_segments(segments, steps: int = 24) -> List[List[Tuple[float, float]]]:
    subpaths: List[List[Tuple[float, float]]] = []
    current: List[Tuple[float, float]] = []
    for seg in segments:
        kind = seg.__class__.__name__
        if kind == "Move":
            if len(current) >= 3:
                subpaths.append(current)
            current = [(seg.end.x, seg.end.y)]
        elif kind == "Close":
            if current:
                current.append(current[0])
                if len(current) >= 4:
                    subpaths.append(current)
                current = []
        elif kind == "Line":
            current.append((seg.end.x, seg.end.y))
        elif kind in ("QuadraticBezier", "CubicBezier", "Arc"):
            for i in range(1, steps + 1):
                t = i / steps
                pt = seg.point(t)
                current.append((pt.x, pt.y))
    if len(current) >= 3:
        subpaths.append(current)
    return subpaths


def _load_silhouette(svg_path: Union[str, Path],
                     curve_steps: int = 48) -> Optional[Polygon]:
    doc = SVG.parse(str(svg_path))
    polys = []
    for shape in doc.elements():
        if not hasattr(shape, "segments"):
            continue
        if _is_background_fill(getattr(shape, "fill", None)):
            continue
        try:
            segments = list(shape.segments(transformed=True))
        except Exception:
            continue
        if not segments:
            continue
        subpaths = _flatten_path_segments(segments, steps=curve_steps)
        rings = []
        for pts in subpaths:
            try:
                p = Polygon(pts)
                if not p.is_valid:
                    p = p.buffer(0)
                if not p.is_empty and p.area > 1e-9:
                    rings.append(p)
            except Exception:
                continue
        if not rings:
            continue
        rings.sort(key=lambda r: r.area, reverse=True)
        used = [False] * len(rings)
        for i, outer in enumerate(rings):
            if used[i]:
                continue
            holes = []
            for j, inner in enumerate(rings):
                if i == j or used[j]:
                    continue
                if outer.contains(inner):
                    holes.append(inner)
                    used[j] = True
            used[i] = True
            poly = outer
            for h in holes:
                poly = poly.difference(h)
            polys.append(poly)
    if not polys:
        return None
    merged = unary_union(polys)
    return None if merged.is_empty else merged


# --------------------------------------------------------------------------
# triangulate + extrude one flat polygon (local 2D -> local 3D slab)
# --------------------------------------------------------------------------
def _triangulate_polygon(
    poly: Polygon,
) -> Tuple[np.ndarray, np.ndarray, Polygon]:
    poly = orient(poly, sign=1.0)
    rings = [np.array(poly.exterior.coords[:-1], dtype=np.float64)]
    for interior in poly.interiors:
        rings.append(np.array(interior.coords[:-1], dtype=np.float64))
    vertices = np.vstack(rings)
    ring_ends = np.cumsum([len(r) for r in rings]).astype(np.uint32)
    tri_idx = earcut.triangulate_float64(vertices, ring_ends)
    tri_idx = np.asarray(tri_idx).reshape(-1, 3)
    return vertices, tri_idx, poly


def _extrude_polygon(
    poly: Polygon, depth: float, z0: float = 0.0
) -> Tuple[List[Tuple[float, float, float]], List[Tuple[int, int, int]]]:
    """Extrude a 2D polygon (x,y) into a 3D slab: returns verts as
    (x, y, z0) and (x, y, z0+depth) triples plus faces."""
    verts: List[Tuple[float, float, float]] = []
    faces: List[Tuple[int, int, int]] = []
    top_pts, top_tris, poly = _triangulate_polygon(poly)

    def add_wall(ring_coords):
        n = len(ring_coords)
        base = len(verts)
        for (x, y) in ring_coords:
            verts.append((x, y, z0))
        for (x, y) in ring_coords:
            verts.append((x, y, z0 + depth))
        for i in range(n):
            j = (i + 1) % n
            b0, b1 = base + i, base + j
            t0, t1 = base + n + i, base + n + j
            faces.append((b0, b1, t0))
            faces.append((b1, t1, t0))

    add_wall(list(poly.exterior.coords[:-1]))
    for interior in poly.interiors:
        add_wall(list(interior.coords[:-1]))

    base_bottom = len(verts)
    for (x, y) in top_pts:
        verts.append((x, y, z0))
    for tri in top_tris:
        faces.append((base_bottom + int(tri[0]), base_bottom + int(tri[2]),
                      base_bottom + int(tri[1])))

    base_top = len(verts)
    for (x, y) in top_pts:
        verts.append((x, y, z0 + depth))
    for tri in top_tris:
        faces.append((base_top + int(tri[0]), base_top + int(tri[1]),
                      base_top + int(tri[2])))

    return verts, faces


def _build_vertical_panel(
    svg_path: Union[str, Path], thickness: float = 3.0, curve_steps: int = 48
) -> Tuple[List[Tuple[float, float, float]], List[Tuple[int, int, int]]]:
    """
    SVG -> one thin VERTICAL standing panel mesh (verts list, faces list),
    in world axes: X = radial (outward from center), Y = tangential
    (panel thickness direction), Z = height (feet at Z=0, top of the
    shape at the highest Z).
    """
    geom = _load_silhouette(svg_path, curve_steps)
    if geom is None:
        raise ValueError(f"no fillable shapes found in {svg_path}")

    _, _, _, maxy = geom.bounds
    # SVG y grows downward; flip so the top of the image becomes the
    # highest world Z (standing upright, feet at the bottom / Z=0-ish).
    flipped = affine_transform(geom, [1, 0, 0, -1, 0, maxy])

    polys = [flipped] if flipped.geom_type == "Polygon" else list(flipped.geoms)
    all_verts: List[Tuple[float, float, float]] = []
    all_faces: List[Tuple[int, int, int]] = []
    for poly in polys:
        if poly.is_empty or poly.area < 1e-9:
            continue
        # local (x, y) = (radial "u", height "z"); extrude direction
        # becomes the panel's thin tangential thickness
        v, f = _extrude_polygon(poly, thickness)
        offset = len(all_verts)
        # remap local (u, height, tangential) -> world (u, tangential, height)
        remapped = [(u, tang, h) for (u, h, tang) in v]
        all_verts.extend(remapped)
        all_faces.extend((a + offset, b + offset, c + offset) for a, b, c in f)

    if not all_verts:
        raise ValueError(f"shape in {svg_path} produced no geometry")
    return all_verts, all_faces


# --------------------------------------------------------------------------
# radial array (rotate copies around the vertical Z axis)
# --------------------------------------------------------------------------
def _rotate_z(
    verts: List[Tuple[float, float, float]], angle_deg: float
) -> List[Tuple[float, float, float]]:
    """Rotate around world Z (height) axis; X/Y (radial/tangential) spin,
    Z (height) stays fixed — keeps every copy standing upright."""
    a = np.radians(angle_deg)
    c, s = np.cos(a), np.sin(a)
    out: List[Tuple[float, float, float]] = []
    for x, y, z in verts:
        out.append((x * c - y * s, x * s + y * c, z))
    return out


def _radial_array(
    verts: List[Tuple[float, float, float]],
    faces: List[Tuple[int, int, int]],
    count: int,
    radius_offset: float = 0.0,
    pivot: str = "left",
) -> Tuple[List[Tuple[float, float, float]], List[Tuple[int, int, int]]]:
    """
    Duplicate one standing panel `count` times evenly around a full
    circle, rotating around the vertical Z axis at the panel's edge.

    pivot (applies to the radial/X coordinate):
        "left"   - panel's min-X edge sits on the axis (fans outward, +X)
        "right"  - panel's max-X edge sits on the axis (mirrors "left")
        "center" - panel's horizontal center sits on the axis
    """
    if not isinstance(count, int) or count < 1:
        raise ValueError(f"count must be >= 1, got {count!r}")
    if not isinstance(radius_offset, (int, float)) or isinstance(radius_offset, bool):
        raise ValueError(
            f"radius_offset must be a number, got {radius_offset!r}")
    if pivot not in _VALID_PIVOTS:
        raise ValueError(
            f"pivot must be one of {sorted(_VALID_PIVOTS)}, got {pivot!r}")

    arr = np.array(verts, dtype=np.float64)
    xs = arr[:, 0]
    if pivot == "left":
        shift = -xs.min()
    elif pivot == "right":
        shift = -xs.max()
    else:  # center
        shift = -(xs.min() + xs.max()) / 2.0
    arr[:, 0] += shift + float(radius_offset)

    shifted: List[Tuple[float, float, float]] = [tuple(v) for v in arr]

    all_verts: List[Tuple[float, float, float]] = []
    all_faces: List[Tuple[int, int, int]] = []
    angle_step = 360.0 / count
    for i in range(count):
        rotated = _rotate_z(shifted, i * angle_step)
        offset = len(all_verts)
        all_verts.extend(rotated)
        all_faces.extend((a + offset, b + offset, c + offset) for a, b, c in faces)

    return all_verts, all_faces


# --------------------------------------------------------------------------
# OBJ writer + top-level API (single file)
# --------------------------------------------------------------------------
def _write_obj(
    verts: List[Tuple[float, float, float]],
    faces: List[Tuple[int, int, int]],
    dst: Union[str, Path],
) -> None:
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(dst, "w", encoding="utf-8") as f:
        f.write("# generated by radial_array_obj.py (vertical radial array)\n")
        for x, y, z in verts:
            f.write(f"v {x:.6f} {y:.6f} {z:.6f}\n")
        for a, b, c in faces:
            f.write(f"f {a + 1} {b + 1} {c + 1}\n")


def _convert_and_save(
    svg_path: Union[str, Path], output_path: Union[str, Path],
    count: int = 8, thickness: float = 3.0,
    radius_offset: float = 0.0, pivot: str = "left",
    curve_steps: int = 48,
    progress_callback: ProgressCallback = None
) -> Tuple[int, int]:
    if progress_callback:
        progress_callback(10)
    panel_verts, panel_faces = _build_vertical_panel(
        svg_path, thickness=thickness, curve_steps=curve_steps)
    if progress_callback:
        progress_callback(50)
    verts, faces = _radial_array(panel_verts, panel_faces, count=count,
                                 radius_offset=radius_offset, pivot=pivot)
    if progress_callback:
        progress_callback(85)
    _write_obj(verts, faces, output_path)
    if progress_callback:
        progress_callback(100)
    return len(verts), len(faces)


# --------------------------------------------------------------------------
# batch: convert every SVG in a folder, one by one
# --------------------------------------------------------------------------
def _convert_folder(
    input_dir: Union[str, Path],
    output_dir: Optional[Union[str, Path]] = None,
    count: int = 8, thickness: float = 3.0,
    radius_offset: float = 0.0, pivot: str = "left",
    curve_steps: int = 48,
    progress_callback: ProgressCallback = None
) -> Dict[str, List[Tuple]]:
    """
    Auto-detect and convert every .svg file found in `input_dir`,
    including any subfolders, into its own .obj, written to
    `output_dir` (default: input_dir itself). Per-file conversion
    errors are recorded in the "failed" list rather than aborting the
    whole batch; environment errors (bad input dir, unwritable output
    dir) are raised.

    progress_callback(done, total, current_filename) is called after
    each file (success or failure) if provided.

    Returns a dict: {"ok": [(svg_path, obj_path, n_verts, n_faces), ...],
                      "failed": [(svg_path, error_message), ...]}
    """
    input_dir = Path(input_dir)
    if not input_dir.is_dir():
        raise NotADirectoryError(f"{input_dir} is not a folder")

    output_dir = Path(output_dir) if output_dir else input_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    # Pre-check that output_dir is writable so a permission error does not
    # get recorded as a per-file conversion failure for every file.
    # Use a unique probe name to avoid collisions in concurrent runs.
    probe = output_dir / f".radial_array_write_probe_{uuid.uuid4().hex}"
    try:
        with open(probe, "w", encoding="utf-8") as fh:
            fh.write("ok")
    except OSError as exc:
        raise RuntimeError(
            f"output directory is not writable: {output_dir} ({exc})"
        ) from exc
    finally:
        try:
            probe.unlink()
        except OSError:
            pass

    # always search this folder AND every subfolder for .svg files
    svg_files = sorted(
        p for p in input_dir.glob("**/*.svg") if p.suffix.lower() == ".svg"
    )

    results: Dict[str, List[Tuple]] = {"ok": [], "failed": []}
    total = len(svg_files)

    if total == 0:
        if progress_callback:
            progress_callback(0, 0, "")
        return results

    for i, svg_path in enumerate(svg_files, start=1):
        # preserve subfolder structure when recursive
        rel = svg_path.relative_to(input_dir)
        obj_path = (output_dir / rel).with_suffix(".obj")

        try:
            nv, nf = _convert_and_save(
                svg_path, obj_path,
                count=count, thickness=thickness,
                radius_offset=radius_offset, pivot=pivot,
                curve_steps=curve_steps,
            )
            results["ok"].append((str(svg_path), str(obj_path), nv, nf))
        except Exception as e:
            results["failed"].append((str(svg_path), str(e)))

        if progress_callback:
            progress_callback(i, total, svg_path.name)

    return results


# --------------------------------------------------------------------------
# public entry point
# --------------------------------------------------------------------------
def run(input_dir: str, output_dir: Optional[str] = None, count: int = 8,
        thickness: float = 3.0, pivot: str = "left",
        progress_callback: ProgressCallback = None) -> Dict[str, List[Tuple]]:
    """Convert SVG shape(s) into radial arrays of standing vertical panels.

    Accepts either a single .svg file or a folder. In single-file mode the
    shape is arrayed `count` times around a vertical axis and written to
    `output_dir` (treated as the output .obj path). In folder mode every
    .svg found recursively under `input_dir` is converted into its own
    .obj under `output_dir`, preserving subfolder structure.

    Args:
        input_dir: Path to a single .svg file OR a folder containing SVGs.
        output_dir: Output .obj path (single-file mode) or output folder
            (folder mode). Defaults to the input location.
        count: Number of radial copies to place around the axis (>= 1).
        thickness: Panel thickness in the tangential direction (> 0).
        pivot: Which edge of the panel sits on the axis: "left", "right",
            or "center".
        progress_callback: Optional callable. In single-file mode called as
            progress_callback(percent). In folder mode called as
            progress_callback(done, total, filename).

    Returns:
        A dict with keys "ok" and "failed". "ok" holds tuples of
        (svg_path, obj_path, n_verts, n_faces); "failed" holds tuples of
        (svg_path, error_message). In single-file mode "ok" contains one
        entry and "failed" is empty on success.

    Raises:
        ValueError: If `input_dir` is empty, `count` < 1, `thickness` <= 0,
            `pivot` is invalid, or the input path does not exist.
        RuntimeError: If a required dependency is missing, the output
            directory is not writable, or a single-file conversion fails.
    """
    if not isinstance(input_dir, str) or not input_dir.strip():
        raise ValueError("input_dir must be a non-empty path string.")
    if not isinstance(count, int) or isinstance(count, bool) or count < 1:
        raise ValueError(f"count must be a positive integer, got {count!r}.")
    if not isinstance(thickness, (int, float)) or isinstance(thickness, bool) \
            or thickness <= 0:
        raise ValueError(f"thickness must be a positive number, got {thickness!r}.")
    if pivot not in _VALID_PIVOTS:
        raise ValueError(
            f"pivot must be one of {sorted(_VALID_PIVOTS)}, got {pivot!r}.")

    src = Path(input_dir)
    if not src.exists():
        raise ValueError(f"input path does not exist: {input_dir}")

    if src.is_dir():
        return _convert_folder(
            src,
            output_dir=output_dir,
            count=count,
            thickness=thickness,
            pivot=pivot,
            progress_callback=progress_callback,
        )

    if src.suffix.lower() != ".svg":
        raise ValueError(f"input file is not an .svg: {input_dir}")

    if output_dir is None:
        obj_path = src.with_suffix(".obj")
    else:
        obj_path = Path(output_dir)
        if obj_path.is_dir():
            obj_path = obj_path / (src.stem + ".obj")
        elif obj_path.suffix.lower() != ".obj":
            obj_path = obj_path.with_suffix(".obj")

    try:
        nv, nf = _convert_and_save(
            src, obj_path,
            count=count, thickness=thickness,
            pivot=pivot,
            progress_callback=progress_callback,
        )
    except ValueError:
        raise
    except Exception as e:
        raise RuntimeError(f"failed to convert {input_dir}: {e}") from e

    return {"ok": [(str(src), str(obj_path), nv, nf)], "failed": []}
