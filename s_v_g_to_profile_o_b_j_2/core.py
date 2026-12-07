# -*- coding: utf-8 -*-
"""
profile_to_obj.py

Build a 3D solid of revolution (lathe) OBJ from a single SVG profile.
Give it an SVG containing either:
    - HALF of the shape's outline (profile drawn to one side of the axis), or
    - the FULL symmetric silhouette (like a front view of a lamp/vase),
and it revolves the profile 360 degrees around the vertical axis.

Perfect for lamps, vases, bottles, chess pieces, table legs, etc.

How it works
------------
1. Parse the SVG into a filled 2D silhouette (same loader style as
   views_to_obj.py).
2. Sample the silhouette with horizontal scanlines from bottom to top,
   measuring the radius (distance from the rotation axis to the outline)
   at each height.
3. Sweep that radius profile around the axis: each height becomes a ring
   of vertices, rings are stitched into quads/triangles, and zero-radius
   spots (tips) collapse into apex points. Flat tops/bottoms with radius
   are closed with cap fans so the mesh is watertight.

Coordinate convention:
    SVG image Y (down) -> world Z (height, inverted so "up" is up)
    radius revolves in the world X/Y plane.

Dependencies:
    pip install svgelements shapely numpy
"""

from pathlib import Path
import numpy as np
from svgelements import SVG
from shapely.geometry import Polygon, LineString
from shapely.ops import unary_union


# --------------------------------------------------------------------------
# SVG -> silhouette geometry (same approach as views_to_obj.py)
# --------------------------------------------------------------------------
def _is_background_fill(fill) -> bool:
    if fill is None or str(fill).lower() in ("none", "transparent"):
        return True
    try:
        r, g, b = fill.red, fill.green, fill.blue
        return r > 245 and g > 245 and b > 245
    except Exception:
        return False


def _flatten_path_segments(segments, steps=24):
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


def load_silhouette(svg_path, curve_steps=24):
    """Parse an SVG -> single shapely geometry of all filled shapes."""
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
def extract_profile(geom, axis="auto", height_samples=200):
    """
    Sample the silhouette with horizontal scanlines and return
    (z_values, radii) as numpy arrays, ordered bottom -> top in world Z.

    axis:
        "auto"   - guess: if the shape looks symmetric use its centerline,
                   otherwise treat the LEFT edge of the bbox as the axis
                   (i.e. the SVG contains only the right half-profile).
        "center" - rotation axis is the bbox horizontal center.
        "left"   - rotation axis is the bbox left edge (half-profile drawn
                   to the right of the axis).
        "right"  - rotation axis is the bbox right edge (half-profile drawn
                   to the left of the axis).
        float    - explicit axis x-coordinate in SVG units.
    """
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
        # symmetry test: compare left-half area vs mirrored right-half area
        left_half = geom.intersection(
            Polygon([(minx, miny), (cx, miny), (cx, maxy), (minx, maxy)]))
        right_half = geom.intersection(
            Polygon([(cx, miny), (maxx, miny), (maxx, maxy), (cx, maxy)]))
        la, ra = left_half.area, right_half.area
        if la > 1e-9 and ra > 1e-9 and 0.85 < la / ra < 1.15:
            axis_x = cx          # looks like a full symmetric silhouette
        else:
            axis_x = minx        # looks like a half-profile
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
        # gather all intersection x-coords, take the farthest from the axis
        xs = []
        parts = getattr(hit, "geoms", [hit])
        for part in parts:
            if part.geom_type == "Point":
                xs.append(part.x)
            else:
                xs.extend(c[0] for c in part.coords)
        radii[i] = max(abs(x - axis_x) for x in xs) if xs else 0.0

    # SVG y grows downward; flip so index 0 = bottom of the object
    zs = (maxy - ys)          # world height values, bottom -> top? not yet
    order = np.argsort(zs)
    return zs[order], radii[order]


# --------------------------------------------------------------------------
# revolve profile -> mesh
# --------------------------------------------------------------------------
def revolve(zs, radii, segments=64, close_caps=True, min_radius_ratio=1e-3):
    """
    Sweep the (z, r) profile 360 degrees around the Z axis.
    Returns (vertices Nx3 float array, faces Mx3 int array).
    """
    max_r = float(radii.max())
    if max_r <= 0:
        raise ValueError("profile has zero radius everywhere - nothing to revolve")
    eps = max_r * min_radius_ratio

    thetas = np.linspace(0.0, 2.0 * np.pi, segments, endpoint=False)
    cos_t, sin_t = np.cos(thetas), np.sin(thetas)

    verts = []
    faces = []
    # ring_index[i] = ("ring", start_vertex) or ("apex", vertex) per profile row
    rows = []

    for z, r in zip(zs, radii):
        if r <= eps:
            rows.append(("apex", len(verts)))
            verts.append((0.0, 0.0, z))
        else:
            rows.append(("ring", len(verts)))
            for c, s in zip(cos_t, sin_t):
                verts.append((r * c, r * s, z))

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
        # apex->apex: zero-thickness stretch, nothing to emit

    if close_caps:
        # bottom cap (first ring, if it has radius): fan facing downward
        kind, start = rows[0]
        if kind == "ring":
            center = len(verts)
            verts.append((0.0, 0.0, zs[0]))
            for k in range(segments):
                faces.append((center, ring_v(start, k + 1), ring_v(start, k)))
        # top cap (last ring): fan facing upward
        kind, start = rows[-1]
        if kind == "ring":
            center = len(verts)
            verts.append((0.0, 0.0, zs[-1]))
            for k in range(segments):
                faces.append((center, ring_v(start, k), ring_v(start, k + 1)))

    return np.array(verts, dtype=np.float64), np.array(faces, dtype=np.int64)


# --------------------------------------------------------------------------
# OBJ writer + top-level API
# --------------------------------------------------------------------------
def write_obj(verts, faces, dst):
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(dst, "w", encoding="utf-8") as f:
        f.write("# generated by profile_to_obj.py (surface of revolution)\n")
        for x, y, z in verts:
            f.write(f"v {x:.6f} {y:.6f} {z:.6f}\n")
        for a, b, c in faces:
            f.write(f"f {a + 1} {b + 1} {c + 1}\n")


def convert(profile_svg, axis="auto", height_samples=200, segments=64,
            curve_steps=24, close_caps=True):
    """SVG profile -> (verts, faces) revolved mesh."""
    geom = load_silhouette(profile_svg, curve_steps)
    if geom is None:
        raise ValueError(f"no fillable shapes found in {profile_svg}")
    zs, radii = extract_profile(geom, axis=axis, height_samples=height_samples)
    return revolve(zs, radii, segments=segments, close_caps=close_caps)


def convert_and_save(profile_svg, output_path, axis="auto",
                     height_samples=200, segments=64,
                     progress_callback=None, **kw):
    if progress_callback:
        progress_callback(10)
    verts, faces = convert(profile_svg, axis=axis,
                           height_samples=height_samples,
                           segments=segments, **kw)
    if progress_callback:
        progress_callback(80)
    write_obj(verts, faces, output_path)
    if progress_callback:
        progress_callback(100)
    return len(verts), len(faces)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Revolve an SVG profile into an OBJ")
    ap.add_argument("svg", help="input SVG (half-profile or full silhouette)")
    ap.add_argument("obj", help="output OBJ path")
    ap.add_argument("--axis", default="auto",
                    help="auto | center | left | right | <x-coordinate>")
    ap.add_argument("--rows", type=int, default=200,
                    help="vertical profile samples (smoothness along height)")
    ap.add_argument("--segments", type=int, default=64,
                    help="ring segments around the axis (roundness)")
    args = ap.parse_args()

    axis = args.axis
    try:
        axis = float(axis)
    except ValueError:
        pass

    nv, nf = convert_and_save(args.svg, args.obj, axis=axis,
                              height_samples=args.rows,
                              segments=args.segments)
    print(f"wrote {args.obj}: {nv} vertices, {nf} faces")