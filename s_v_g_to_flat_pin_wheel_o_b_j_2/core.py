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
import numpy as np
from svgelements import SVG
from shapely.geometry import Polygon
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
import mapbox_earcut as earcut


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
def _triangulate_polygon(poly: Polygon):
    poly = orient(poly, sign=1.0)
    rings = [np.array(poly.exterior.coords[:-1], dtype=np.float64)]
    for interior in poly.interiors:
        rings.append(np.array(interior.coords[:-1], dtype=np.float64))
    vertices = np.vstack(rings)
    ring_ends = np.cumsum([len(r) for r in rings]).astype(np.uint32)
    tri_idx = earcut.triangulate_float64(vertices, ring_ends)
    tri_idx = np.asarray(tri_idx).reshape(-1, 3)
    return vertices, tri_idx, poly


def _extrude_polygon(poly: Polygon, depth: float, z0: float = 0.0):
    verts, faces = [], []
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


def build_blade(svg_path, thickness=4.0, curve_steps=24):
    """SVG -> one extruded flat blade mesh (verts list, faces list)."""
    geom = load_silhouette(svg_path, curve_steps)
    if geom is None:
        raise ValueError(f"no fillable shapes found in {svg_path}")

    polys = [geom] if geom.geom_type == "Polygon" else list(geom.geoms)
    all_verts, all_faces = [], []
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
def _rotate_z(verts, angle_deg):
    a = np.radians(angle_deg)
    c, s = np.cos(a), np.sin(a)
    out = []
    for x, y, z in verts:
        out.append((x * c - y * s, x * s + y * c, z))
    return out


def radial_array(verts, faces, count, radius_offset=0.0, pivot="left"):
    """
    Duplicate one blade `count` times evenly around a full circle, rotating
    around the vertical Z axis. Returns combined (verts, faces).

    pivot:
        "left"   - blade's min-X edge at the axis (blade points outward, +X)
        "right"  - blade's max-X edge at the axis (mirrors "left")
        "center" - blade's horizontal center at the axis
    """
    verts = np.array(verts, dtype=np.float64)
    xs = verts[:, 0]
    if pivot == "left":
        shift = -xs.min()
    elif pivot == "right":
        shift = -xs.max()
    else:  # center
        shift = -(xs.min() + xs.max()) / 2.0
    verts[:, 0] += shift + radius_offset

    verts = [tuple(v) for v in verts]

    all_verts, all_faces = [], []
    angle_step = 360.0 / count
    for i in range(count):
        rotated = _rotate_z(verts, i * angle_step)
        offset = len(all_verts)
        all_verts.extend(rotated)
        all_faces.extend((a + offset, b + offset, c + offset) for a, b, c in faces)

    return all_verts, all_faces


# --------------------------------------------------------------------------
# OBJ writer + top-level API
# --------------------------------------------------------------------------
def write_obj(verts, faces, dst):
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(dst, "w", encoding="utf-8") as f:
        f.write("# generated by radial_array_obj.py (radial blade array)\n")
        for x, y, z in verts:
            f.write(f"v {x:.6f} {y:.6f} {z:.6f}\n")
        for a, b, c in faces:
            f.write(f"f {a + 1} {b + 1} {c + 1}\n")


def convert_and_save(svg_path, output_path, count=8, thickness=4.0,
                     radius_offset=0.0, pivot="left", curve_steps=24,
                     progress_callback=None):
    if progress_callback:
        progress_callback(10)
    blade_verts, blade_faces = build_blade(svg_path, thickness=thickness,
                                           curve_steps=curve_steps)
    if progress_callback:
        progress_callback(50)
    verts, faces = radial_array(blade_verts, blade_faces, count=count,
                                radius_offset=radius_offset, pivot=pivot)
    if progress_callback:
        progress_callback(85)
    write_obj(verts, faces, output_path)
    if progress_callback:
        progress_callback(100)
    return len(verts), len(faces)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(
        description="Array an SVG blade shape radially into an OBJ")
    ap.add_argument("svg", help="input blade SVG")
    ap.add_argument("obj", help="output OBJ path")
    ap.add_argument("--count", type=int, default=8, help="number of blades")
    ap.add_argument("--thickness", type=float, default=4.0,
                    help="blade thickness (extrusion depth)")
    ap.add_argument("--pivot", default="left",
                    choices=["left", "right", "center"],
                    help="which edge of the blade sits at the center")
    ap.add_argument("--radius-offset", type=float, default=0.0,
                    help="shift blades outward from center by this much")
    args = ap.parse_args()

    nv, nf = convert_and_save(args.svg, args.obj, count=args.count,
                              thickness=args.thickness, pivot=args.pivot,
                              radius_offset=args.radius_offset)
    print(f"wrote {args.obj}: {nv} vertices, {nf} faces")