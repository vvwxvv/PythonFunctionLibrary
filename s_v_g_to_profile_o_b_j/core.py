# -*- coding: utf-8 -*-
"""
profile_to_obj.py

Build a 3D solid of revolution (lathe) OBJ from a single SVG profile.

The SVG may contain either HALF of the shape's outline (profile drawn to one
side of the rotation axis) or the FULL symmetric silhouette (front view of a
lamp/vase). The profile is revolved 360 degrees around the vertical axis.

Coordinate convention:
    SVG image Y (down) -> world Z (height, inverted so "up" is up)
    radius revolves in the world X/Y plane.

Dependencies:
    pip install svgelements shapely numpy
"""

from pathlib import Path
from typing import Callable, Optional, Tuple, Union

import numpy as np
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union
from svgelements import SVG

AxisSpec = Union[str, float, int]

# --------------------------------------------------------------------------
# SVG -> silhouette geometry
# --------------------------------------------------------------------------


def _is_background_fill(fill) -> bool:
    """Return True if a fill color is absent, transparent, or near-white."""
    if fill is None or str(fill).lower() in ("none", "transparent"):
        return True
    try:
        r, g, b = fill.red, fill.green, fill.blue
        return r > 245 and g > 245 and b > 245
    except Exception:
        return False


def _flatten_path_segments(segments, steps: int = 24):
    """Flatten svgelements path segments into lists of (x, y) points."""
    subpaths = []
    current = []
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


def _load_silhouette(svg_path: str, curve_steps: int = 24):
    """Parse an SVG into a single shapely geometry of all filled shapes."""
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
# silhouette -> radius profile r(z)
# --------------------------------------------------------------------------


def _extract_profile(geom, axis: AxisSpec = "auto", height_samples: int = 200):
    """Sample the silhouette with horizontal scanlines -> (z_values, radii)."""
    minx, miny, maxx, maxy = geom.bounds
    cx = (minx + maxx) / 2.0

    if isinstance(axis, (int, float)) and not isinstance(axis, bool):
        axis_x = float(axis)
    elif axis == "center":
        axis_x = cx
    elif axis == "left":
        axis_x = minx
    elif axis == "right":
        axis_x = maxx
    elif axis == "auto":
        left_half = geom.intersection(
            Polygon([(minx, miny), (cx, miny), (cx, maxy), (minx, maxy)]))
        right_half = geom.intersection(
            Polygon([(cx, miny), (maxx, miny), (maxx, maxy), (cx, maxy)]))
        la, ra = left_half.area, right_half.area
        if la > 1e-9 and ra > 1e-9 and 0.85 < la / ra < 1.15:
            axis_x = cx
        else:
            axis_x = minx
    else:
        raise ValueError(f"bad axis option: {axis!r}")

    pad = (maxy - miny) * 1e-6 + 1e-9
    ys = np.linspace(miny + pad, maxy - pad, height_samples)
    radii = np.zeros(height_samples)

    for i, y in enumerate(ys):
        scan = LineString([(minx - 1.0, y), (maxx + 1.0, y)])
        hit = geom.intersection(scan)
        if hit.is_empty:
            radii[i] = 0.0
            continue
        xs = []
        parts = getattr(hit, "geoms", [hit])
        for part in parts:
            if part.geom_type == "Point":
                xs.append(part.x)
            else:
                xs.extend(c[0] for c in part.coords)
        radii[i] = max(abs(x - axis_x) for x in xs) if xs else 0.0

    zs = maxy - ys
    order = np.argsort(zs)
    return zs[order], radii[order]


# --------------------------------------------------------------------------
# revolve profile -> mesh
# --------------------------------------------------------------------------


def _revolve(zs, radii, segments: int = 64, close_caps: bool = True,
             min_radius_ratio: float = 1e-3):
    """Sweep the (z, r) profile 360 degrees around the Z axis -> (verts, faces)."""
    max_r = float(radii.max())
    if max_r <= 0:
        raise ValueError("profile has zero radius everywhere - nothing to revolve")
    eps = max_r * min_radius_ratio

    thetas = np.linspace(0.0, 2.0 * np.pi, segments, endpoint=False)
    cos_t, sin_t = np.cos(thetas), np.sin(thetas)

    verts = []
    faces = []
    rows = []

    for z, r in zip(zs, radii):
        if r <= eps:
            rows.append(("apex", len(verts)))
            verts.append((0.0, 0.0, float(z)))
        else:
            rows.append(("ring", len(verts)))
            for c, s in zip(cos_t, sin_t):
                verts.append((float(r * c), float(r * s), float(z)))

    def ring_v(start, k):
        return start + (k % segments)

    for i in range(len(rows) - 1):
        kind_a, a = rows[i]
        kind_b, b = rows[i + 1]
        if kind_a == "ring" and kind_b == "ring":
            for k in range(segments):
                v0 = ring_v(a, k)
                v1 = ring_v(a, k + 1)
                v2 = ring_v(b, k + 1)
                v3 = ring_v(b, k)
                faces.append((v0, v1, v2))
                faces.append((v0, v2, v3))
        elif kind_a == "ring" and kind_b == "apex":
            for k in range(segments):
                faces.append((ring_v(a, k), ring_v(a, k + 1), b))
        elif kind_a == "apex" and kind_b == "ring":
            for k in range(segments):
                faces.append((a, ring_v(b, k + 1), ring_v(b, k)))

    if close_caps:
        kind, start = rows[0]
        if kind == "ring":
            center = len(verts)
            verts.append((0.0, 0.0, float(zs[0])))
            for k in range(segments):
                faces.append((center, ring_v(start, k + 1), ring_v(start, k)))
        kind, start = rows[-1]
        if kind == "ring":
            center = len(verts)
            verts.append((0.0, 0.0, float(zs[-1])))
            for k in range(segments):
                faces.append((center, ring_v(start, k), ring_v(start, k + 1)))

    return np.array(verts, dtype=np.float64), np.array(faces, dtype=np.int64)


# --------------------------------------------------------------------------
# OBJ writer
# --------------------------------------------------------------------------


def _write_obj(verts, faces, dst: Path) -> None:
    """Write vertices and faces to an OBJ file."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(dst, "w", encoding="utf-8") as f:
        f.write("# generated by profile_to_obj.py (surface of revolution)\n")
        for x, y, z in verts:
            f.write(f"v {x:.6f} {y:.6f} {z:.6f}\n")
        for a, b, c in faces:
            f.write(f"f {a + 1} {b + 1} {c + 1}\n")


# --------------------------------------------------------------------------
# public entry point
# --------------------------------------------------------------------------


def run(
    profile_svg: str,
    output_path: str,
    axis: AxisSpec = "auto",
    height_samples: int = 200,
    segments: int = 64,
    curve_steps: int = 24,
    close_caps: bool = True,
    overwrite: bool = False,
    progress_callback: Optional[Callable[[int], None]] = None,
) -> Tuple[int, int]:
    """Revolve an SVG profile into a watertight OBJ surface of revolution.

    Args:
        profile_svg: Path to the input SVG (half-profile or full silhouette).
        output_path: Destination path for the generated OBJ file.
        axis: Rotation axis selector. One of "auto", "center", "left", "right",
            or an explicit float x-coordinate in SVG units.
        height_samples: Number of vertical scanline samples along the profile.
        segments: Number of ring segments around the axis (roundness).
        curve_steps: Flattening steps per SVG bezier/arc segment.
        close_caps: Whether to close flat top/bottom rings with cap fans.
        overwrite: If False, raise when the output file already exists.
        progress_callback: Optional callback receiving integer 0..100 progress.

    Returns:
        A tuple ``(vertex_count, face_count)`` describing the written mesh.

    Raises:
        ValueError: If inputs are invalid, the SVG has no fillable shapes, or
            the profile has zero radius everywhere.
        RuntimeError: If required dependencies are missing or the SVG cannot
            be parsed.
        FileExistsError: If ``output_path`` exists and ``overwrite`` is False.
    """
    if not isinstance(profile_svg, (str, Path)):
        raise ValueError("profile_svg must be a path string.")
    if not isinstance(output_path, (str, Path)):
        raise ValueError("output_path must be a path string.")
    if not isinstance(height_samples, int) or height_samples < 2:
        raise ValueError("height_samples must be an integer >= 2.")
    if not isinstance(segments, int) or segments < 3:
        raise ValueError("segments must be an integer >= 3.")
    if not isinstance(curve_steps, int) or curve_steps < 1:
        raise ValueError("curve_steps must be an integer >= 1.")

    src = Path(profile_svg)
    if not src.is_file():
        raise ValueError(f"'{profile_svg}' is not a valid file.")

    dst = Path(output_path)
    if dst.exists() and not overwrite:
        raise FileExistsError(
            f"'{output_path}' already exists. Set overwrite=True to replace it.")

    if progress_callback:
        progress_callback(10)

    try:
        geom = _load_silhouette(str(src), curve_steps)
    except ImportError as exc:
        raise RuntimeError(
            "Missing dependency. Install with: pip install svgelements shapely numpy"
        ) from exc
    except Exception as exc:
        raise RuntimeError(f"Failed to parse SVG '{profile_svg}': {exc}") from exc

    if geom is None:
        raise ValueError(f"no fillable shapes found in {profile_svg}")

    if progress_callback:
        progress_callback(30)

    zs, radii = _extract_profile(geom, axis=axis, height_samples=height_samples)

    if progress_callback:
        progress_callback(60)

    verts, faces = _revolve(
        zs, radii, segments=segments, close_caps=close_caps)

    if progress_callback:
        progress_callback(80)

    _write_obj(verts, faces, dst)

    if progress_callback:
        progress_callback(100)

    return int(len(verts)), int(len(faces))
