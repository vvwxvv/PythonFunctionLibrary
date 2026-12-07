# -*- coding: utf-8 -*-
"""
svg_to_obj.py

Batch-convert SVG files into extruded 3D OBJ models.

Each SVG's filled shapes are flattened into 2D polygons (curves sampled
into line segments), overlapping/near-white shapes are merged into one
overall silhouette (nonzero-fill approximation via ring containment),
triangulated with ear-clipping, then extruded along Z by a fixed depth
into a solid mesh (top face + bottom face + side walls), and written out
as a Wavefront .obj file.

This targets "flat icon/silhouette -> simple solid" conversion (e.g. for
3D printing or use as a base mesh), not full multi-color/multi-height
reconstruction of complex illustrations.

Dependencies:
    pip install svgelements shapely mapbox_earcut numpy
"""

import os
from pathlib import Path

import numpy as np
from svgelements import SVG
from shapely.geometry import Polygon
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
import mapbox_earcut as earcut


SVG_EXTS = (".svg",)


# --------------------------------------------------------------------------
# discovery
# --------------------------------------------------------------------------
def collect_svgs(input_dir: Path, recursive: bool = True):
    walker = input_dir.rglob("*") if recursive else input_dir.glob("*")
    return sorted(p for p in walker if p.is_file() and p.suffix.lower() in SVG_EXTS)


# --------------------------------------------------------------------------
# SVG -> flattened polygon(s)
# --------------------------------------------------------------------------
def _is_background_fill(fill) -> bool:
    """Skip 'none' fills and near-white fills (typical SVG background)."""
    if fill is None or str(fill).lower() in ("none", "transparent"):
        return True
    try:
        r, g, b = fill.red, fill.green, fill.blue
        return r > 245 and g > 245 and b > 245
    except Exception:
        return False


def _flatten_path_segments(segments, steps=24):
    """Turn a sequence of svgelements path segments into closed 2D subpaths."""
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
        # unknown segment types are skipped
    if len(current) >= 3:
        subpaths.append(current)
    return subpaths


def svg_to_silhouette(svg_path: Path, curve_steps: int = 24):
    """
    Parse one SVG and return a single shapely geometry (Polygon/MultiPolygon)
    representing the overall filled silhouette, in SVG user-space units.
    """
    doc = SVG.parse(str(svg_path))
    polys = []

    for shape in doc.elements():
        if not hasattr(shape, "segments"):
            continue
        fill = getattr(shape, "fill", None)
        if _is_background_fill(fill):
            continue
        try:
            segments = list(shape.segments(transformed=True))
        except Exception:
            continue
        if not segments:
            continue

        subpaths = _flatten_path_segments(segments, steps=curve_steps)
        if not subpaths:
            continue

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

        # nonzero-fill approximation: rings fully inside another ring of
        # the SAME shape become holes in that ring
        rings.sort(key=lambda r: r.area, reverse=True)
        used = [False] * len(rings)
        shape_polys = []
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
            shape_polys.append(poly)

        polys.extend(shape_polys)

    if not polys:
        return None

    # merge all shapes into one overall silhouette
    merged = unary_union(polys)
    if merged.is_empty:
        return None
    return merged


# --------------------------------------------------------------------------
# triangulation + extrusion
# --------------------------------------------------------------------------
def _triangulate_polygon(poly: Polygon):
    poly = orient(poly, sign=1.0)  # exterior CCW, holes CW
    rings = [np.array(poly.exterior.coords[:-1], dtype=np.float64)]
    for interior in poly.interiors:
        rings.append(np.array(interior.coords[:-1], dtype=np.float64))

    vertices = np.vstack(rings)
    ring_ends = np.cumsum([len(r) for r in rings]).astype(np.uint32)
    tri_idx = earcut.triangulate_float64(vertices, ring_ends)
    tri_idx = np.asarray(tri_idx).reshape(-1, 3)
    return vertices, tri_idx, poly


def _extrude_polygon(poly: Polygon, depth: float, z0: float = 0.0):
    """Return (vertices Nx3 list, faces list of index triples) for one solid."""
    verts = []
    faces = []

    top_pts, top_tris, poly = _triangulate_polygon(poly)

    # ---- side walls: exterior + each hole ring ----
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

    # ---- bottom face (z0), reversed winding ----
    base_bottom = len(verts)
    for (x, y) in top_pts:
        verts.append((x, y, z0))
    for tri in top_tris:
        faces.append((base_bottom + int(tri[0]),
                      base_bottom + int(tri[2]),
                      base_bottom + int(tri[1])))

    # ---- top face (z0 + depth) ----
    base_top = len(verts)
    for (x, y) in top_pts:
        verts.append((x, y, z0 + depth))
    for tri in top_tris:
        faces.append((base_top + int(tri[0]),
                      base_top + int(tri[1]),
                      base_top + int(tri[2])))

    return verts, faces


def silhouette_to_mesh(geom, depth: float, scale: float = 1.0):
    """Extrude a Polygon/MultiPolygon into one combined mesh."""
    polys = [geom] if geom.geom_type == "Polygon" else list(geom.geoms)

    all_verts = []
    all_faces = []
    for poly in polys:
        if poly.is_empty or poly.area < 1e-9:
            continue
        verts, faces = _extrude_polygon(poly, depth)
        offset = len(all_verts)
        all_verts.extend(verts)
        all_faces.extend((a + offset, b + offset, c + offset) for a, b, c in faces)

    if scale != 1.0:
        all_verts = [(x * scale, y * scale, z * scale) for x, y, z in all_verts]

    return all_verts, all_faces


# --------------------------------------------------------------------------
# OBJ writing
# --------------------------------------------------------------------------
def write_obj(vertices, faces, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(dst, "w", encoding="utf-8") as f:
        f.write("# generated by svg_to_obj.py\n")
        for x, y, z in vertices:
            f.write(f"v {x:.6f} {y:.6f} {z:.6f}\n")
        for a, b, c in faces:
            f.write(f"f {a + 1} {b + 1} {c + 1}\n")


# --------------------------------------------------------------------------
# single-file + batch API
# --------------------------------------------------------------------------
def convert_one(svg_path: Path, dst_obj: Path, depth: float = 10.0,
                curve_steps: int = 24, scale: float = 1.0) -> bool:
    """Convert one SVG to one OBJ. Returns True if a mesh was written."""
    geom = svg_to_silhouette(svg_path, curve_steps=curve_steps)
    if geom is None:
        return False
    verts, faces = silhouette_to_mesh(geom, depth=depth, scale=scale)
    if not verts or not faces:
        return False
    write_obj(verts, faces, dst_obj)
    return True


def batch_convert(input_dir, output_dir=None, recursive=True,
                  depth=10.0, curve_steps=24, scale=1.0,
                  progress_callback=None):
    """
    Convert every SVG under input_dir into an OBJ. All OBJs from this batch
    are written flat into one folder named "<input_folder_name>_obj",
    either inside output_dir (if given) or next to input_dir.

    Returns (saved_count, failed_list, dest_dir).
    """
    input_dir = Path(input_dir)
    subfolder_name = f"{input_dir.name}_obj"
    dest_dir = (Path(output_dir) / subfolder_name) if output_dir \
        else (input_dir.parent / subfolder_name)
    dest_dir.mkdir(parents=True, exist_ok=True)

    svgs = collect_svgs(input_dir, recursive)
    n = len(svgs)
    saved = 0
    failed = []
    used_names = set()

    for i, svg in enumerate(svgs, start=1):
        name = svg.stem
        if name in used_names:
            name = f"{svg.parent.name}_{name}"
        used_names.add(name)
        dst = dest_dir / f"{name}.obj"

        try:
            ok = convert_one(svg, dst, depth=depth,
                             curve_steps=curve_steps, scale=scale)
            if ok:
                saved += 1
            else:
                failed.append(f"{svg.name}: no fillable shapes found")
        except Exception as exc:  # noqa: BLE001
            failed.append(f"{svg.name}: {exc}")

        if progress_callback:
            progress_callback(int(i / n * 100) if n else 100)

    return saved, failed, dest_dir