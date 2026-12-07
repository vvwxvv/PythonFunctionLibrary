# -*- coding: utf-8 -*-
"""
radial_array_obj.py

Turn one flat SVG blade/petal shape into a radial array (pinwheel/flower/fan
pattern): give it thickness, then copy + rotate it evenly N times around a
shared vertical axis. This is a "circular pattern" (like propeller blades,
a pinwheel, or a flower), NOT a surface of revolution — each blade stays a
separate flat panel, repeated around a circle.

How it works:
    1. Parse the SVG into a filled 2D silhouette.
    2. Extrude it along Z by a fixed thickness -> one flat solid "blade".
    3. Shift the blade so its pivot edge sits at the world origin.
    4. Duplicate the blade `count` times, rotating each copy by
       360/count degrees around the vertical (Z) axis, and merge them
       into one combined mesh.
    5. Write the result as a single OBJ.

Dependencies:
    pip install svgelements shapely mapbox_earcut numpy
"""

from pathlib import Path
from typing import Callable, List, Optional, Tuple

import numpy as np

try:
    from svgelements import SVG
    from shapely.geometry import Polygon
    from shapely.geometry.polygon import orient
    from shapely.ops import unary_union
    import mapbox_earcut as earcut
except ImportError as exc:  # pragma: no cover - environment guard
    raise RuntimeError(
        "Missing dependency. Install with: "
        "pip install svgelements shapely mapbox_earcut numpy"
    ) from exc


_VALID_PIVOTS = ("left", "right", "center")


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


def _load_silhouette(svg_path: str, curve_steps: int = 24) -> Optional[Polygon]:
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
# triangulate + extrude one flat blade
# --------------------------------------------------------------------------
def _triangulate_polygon(poly: Polygon) -> Tuple[np.ndarray, np.ndarray, Polygon]:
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


def _build_blade(
    svg_path: str, thickness: float = 4.0, curve_steps: int = 24
) -> Tuple[List[Tuple[float, float, float]], List[Tuple[int, int, int]]]:
    """SVG -> one extruded flat blade mesh (verts list, faces list)."""
    geom = _load_silhouette(svg_path, curve_steps)
    if geom is None:
        raise ValueError(f"no fillable shapes found in {svg_path}")

    polys = [geom] if geom.geom_type == "Polygon" else list(geom.geoms)
    all_verts: List[Tuple[float, float, float]] = []
    all_faces: List[Tuple[int, int, int]] = []
    for poly in polys:
        if poly.is_empty or poly.area < 1e-9:
            continue
        v, f = _extrude_polygon(poly, thickness)
        offset = len(all_verts)
        all_verts.extend(v)
        all_faces.extend((a + offset, b + offset, c + offset) for a, b, c in f)
    if not all_verts:
        raise ValueError(f"shape in {svg_path} produced no geometry")
    return all_verts, all_faces


# --------------------------------------------------------------------------
# radial array
# --------------------------------------------------------------------------
def _rotate_z(
    verts: List[Tuple[float, float, float]], angle_deg: float
) -> List[Tuple[float, float, float]]:
    a = np.radians(angle_deg)
    c, s = np.cos(a), np.sin(a)
    out = []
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
    Duplicate one blade `count` times evenly around a full circle, rotating
    around the vertical Z axis. Returns combined (verts, faces).

    pivot:
        "left"   - blade's min-X edge at the axis (blade points outward, +X)
        "right"  - blade's max-X edge at the axis (mirrors "left")
        "center" - blade's horizontal center at the axis
    """
    if not isinstance(count, int) or isinstance(count, bool) or count < 1:
        raise ValueError(f"count must be a positive integer, got {count!r}.")
    if not verts:
        raise ValueError("verts must be non-empty.")

    n_verts = len(verts)
    for face in faces:
        for idx in face:
            if not isinstance(idx, int) or idx < 0 or idx >= n_verts:
                raise ValueError(
                    f"face index {idx!r} out of range for {n_verts} vertices.")

    arr = np.array(verts, dtype=np.float64)
    xs = arr[:, 0]
    if pivot == "left":
        shift = -xs.min()
    elif pivot == "right":
        shift = -xs.max()
    else:  # center
        shift = -(xs.min() + xs.max()) / 2.0
    arr[:, 0] += shift + radius_offset

    shifted = [tuple(v) for v in arr]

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
# OBJ writer + top-level API
# --------------------------------------------------------------------------
def _write_obj(
    verts: List[Tuple[float, float, float]],
    faces: List[Tuple[int, int, int]],
    dst: Path,
) -> None:
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(dst, "w", encoding="utf-8") as f:
        f.write("# generated by radial_array_obj.py (radial blade array)\n")
        for x, y, z in verts:
            f.write(f"v {x:.6f} {y:.6f} {z:.6f}\n")
        for a, b, c in faces:
            f.write(f"f {a + 1} {b + 1} {c + 1}\n")


def run(
    svg_path: str,
    output_path: str,
    count: int = 8,
    thickness: float = 4.0,
    radius_offset: float = 0.0,
    pivot: str = "left",
    curve_steps: int = 24,
    overwrite: bool = True,
    progress_callback: Optional[Callable[[int], None]] = None,
) -> Tuple[int, int]:
    """Array one flat SVG blade shape radially into a single OBJ mesh.

    Parses the SVG into a filled silhouette, extrudes it by ``thickness``,
    then duplicates and rotates it ``count`` times around the vertical Z
    axis, writing the combined mesh to ``output_path``.

    Args:
        svg_path: Path to the input SVG blade shape.
        output_path: Path to the output OBJ file to write.
        count: Number of blades in the radial array (must be >= 1).
        thickness: Extrusion depth of each blade along Z (must be > 0).
        radius_offset: Outward shift of each blade from the center axis.
        pivot: Which blade edge sits at the axis: "left", "right", or "center".
        curve_steps: Number of segments used to flatten curved SVG paths.
        overwrite: If False, raise when ``output_path`` already exists.
        progress_callback: Optional callable receiving integer percent 0..100.

    Returns:
        A tuple ``(vertex_count, face_count)`` of the written mesh.

    Raises:
        ValueError: If inputs are invalid (missing file, bad count/thickness,
            unknown pivot, or no fillable geometry in the SVG).
        RuntimeError: If a required dependency is missing or the output file
            exists while ``overwrite`` is False.
    """
    if not isinstance(svg_path, str) or not svg_path:
        raise ValueError("svg_path must be a non-empty string.")
    if not isinstance(output_path, str) or not output_path:
        raise ValueError("output_path must be a non-empty string.")

    src = Path(svg_path)
    if not src.is_file():
        raise ValueError(f"SVG file not found: '{svg_path}'")

    if not isinstance(count, int) or isinstance(count, bool) or count < 1:
        raise ValueError(f"count must be an integer >= 1, got {count!r}.")
    if not isinstance(thickness, (int, float)) or isinstance(thickness, bool) \
            or thickness <= 0:
        raise ValueError(f"thickness must be a number > 0, got {thickness!r}.")
    if not isinstance(radius_offset, (int, float)) or isinstance(radius_offset, bool):
        raise ValueError(f"radius_offset must be a number, got {radius_offset!r}.")
    if pivot not in _VALID_PIVOTS:
        raise ValueError(
            f"pivot must be one of {_VALID_PIVOTS}, got {pivot!r}.")
    if not isinstance(curve_steps, int) or isinstance(curve_steps, bool) \
            or curve_steps < 1:
        raise ValueError(
            f"curve_steps must be an integer >= 1, got {curve_steps!r}.")

    dst = Path(output_path)
    if dst.exists() and not overwrite:
        raise RuntimeError(
            f"Output file already exists and overwrite is disabled: '{output_path}'")

    if progress_callback:
        progress_callback(10)

    blade_verts, blade_faces = _build_blade(
        svg_path, thickness=float(thickness), curve_steps=curve_steps)

    if progress_callback:
        progress_callback(50)

    verts, faces = _radial_array(
        blade_verts, blade_faces, count=count,
        radius_offset=float(radius_offset), pivot=pivot)

    if progress_callback:
        progress_callback(85)

    _write_obj(verts, faces, dst)

    if progress_callback:
        progress_callback(100)

    return len(verts), len(faces)
