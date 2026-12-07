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

from pathlib import Path
import numpy as np
from svgelements import SVG
from shapely.geometry import Polygon
from shapely.geometry.polygon import orient
from shapely.affinity import affine_transform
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


def load_silhouette(svg_path, curve_steps=48):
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
    """Extrude a 2D polygon (x,y) into a 3D slab: returns verts as
    (x, y, z0) and (x, y, z0+depth) triples plus faces."""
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


def build_vertical_panel(svg_path, thickness=3.0, curve_steps=48):
    """
    SVG -> one thin VERTICAL standing panel mesh (verts list, faces list),
    in world axes: X = radial (outward from center), Y = tangential
    (panel thickness direction), Z = height (feet at Z=0, top of the
    shape at the highest Z).
    """
    geom = load_silhouette(svg_path, curve_steps)
    if geom is None:
        raise ValueError(f"no fillable shapes found in {svg_path}")

    _minx, _miny, _maxx, maxy = geom.bounds
    # SVG y grows downward; flip so the top of the image becomes the
    # highest world Z (standing upright, feet at the bottom / Z=0-ish).
    # affine_transform matrix: [a, b, d, e, xoff, yoff] ->
    #   x' = a*x + b*y + xoff
    #   y' = d*x + e*y + yoff
    flipped = affine_transform(geom, [1, 0, 0, -1, 0, maxy])

    polys = [flipped] if flipped.geom_type == "Polygon" else list(flipped.geoms)
    all_verts, all_faces = [], []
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
def _rotate_z(verts, angle_deg):
    """Rotate around world Z (height) axis; X/Y (radial/tangential) spin,
    Z (height) stays fixed — keeps every copy standing upright."""
    a = np.radians(angle_deg)
    c, s = np.cos(a), np.sin(a)
    out = []
    for x, y, z in verts:
        out.append((x * c - y * s, x * s + y * c, z))
    return out


def radial_array(verts, faces, count, radius_offset=0.0, pivot="left"):
    """
    Duplicate one standing panel `count` times evenly around a full
    circle, rotating around the vertical Z axis at the panel's edge.

    pivot (applies to the radial/X coordinate):
        "left"   - panel's min-X edge sits on the axis (fans outward, +X)
        "right"  - panel's max-X edge sits on the axis (mirrors "left")
        "center" - panel's horizontal center sits on the axis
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
# OBJ writer + top-level API (single file)
# --------------------------------------------------------------------------
def write_obj(verts, faces, dst):
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(dst, "w", encoding="utf-8") as f:
        f.write("# generated by radial_array_obj.py (vertical radial array)\n")
        for x, y, z in verts:
            f.write(f"v {x:.6f} {y:.6f} {z:.6f}\n")
        for a, b, c in faces:
            f.write(f"f {a + 1} {b + 1} {c + 1}\n")


def convert_and_save(svg_path, output_path, count=8, thickness=3.0,
                     radius_offset=0.0, pivot="left", curve_steps=48,
                     progress_callback=None):
    if progress_callback:
        progress_callback(10)
    panel_verts, panel_faces = build_vertical_panel(
        svg_path, thickness=thickness, curve_steps=curve_steps)
    if progress_callback:
        progress_callback(50)
    verts, faces = radial_array(panel_verts, panel_faces, count=count,
                                radius_offset=radius_offset, pivot=pivot)
    if progress_callback:
        progress_callback(85)
    write_obj(verts, faces, output_path)
    if progress_callback:
        progress_callback(100)
    return len(verts), len(faces)


# --------------------------------------------------------------------------
# batch: convert every SVG in a folder, one by one
# --------------------------------------------------------------------------
def convert_folder(input_dir, output_dir=None, count=8, thickness=3.0,
                   radius_offset=0.0, pivot="left", curve_steps=48,
                   progress_callback=None):
    """
    Auto-detect and convert every .svg file found in `input_dir`,
    including any subfolders, into its own .obj, written to
    `output_dir` (default: input_dir itself). Skips files that fail to
    convert and reports them at the end rather than aborting the whole
    batch.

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

    # always search this folder AND every subfolder for .svg files
    svg_files = sorted(
        p for p in input_dir.glob("**/*.svg") if p.suffix.lower() == ".svg"
    )

    results = {"ok": [], "failed": []}
    total = len(svg_files)

    for i, svg_path in enumerate(svg_files, start=1):
        # preserve subfolder structure when recursive
        rel = svg_path.relative_to(input_dir)
        obj_path = (output_dir / rel).with_suffix(".obj")

        try:
            nv, nf = convert_and_save(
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


def convert_task(input_dir, output_dir=None, count=8, thickness=3.0,
                 pivot="left", progress_callback=None, **_ignored_extra):
    """
    App-framework entry point. Matches the parameter names in
    config.json exactly (input_dir, output_dir, count, thickness,
    pivot) and always scans input_dir recursively for SVGs. curve_steps
    and radius_offset are intentionally not exposed here — they use
    the built-in best-quality defaults (curve_steps=48, radius_offset=0.0).

    Accepts and ignores any extra keyword arguments the framework may
    pass, so adding/removing fields in config.json won't break this
    signature again.
    """
    return convert_folder(
        input_dir,
        output_dir=output_dir,
        count=count,
        thickness=thickness,
        pivot=pivot,
        progress_callback=progress_callback,
    )


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(
        description="Array SVG shape(s) radially as standing vertical panels. "
                    "Pass a single .svg file, or a folder to process every "
                    "SVG inside it one by one.")
    ap.add_argument("svg", help="input SVG file OR folder of SVGs")
    ap.add_argument("obj",
                    help="output OBJ file path (single-file mode) OR "
                         "output folder (folder mode)")
    ap.add_argument("--count", type=int, default=8, help="number of copies")
    ap.add_argument("--thickness", type=float, default=3.0,
                    help="panel thickness (tangential direction)")
    ap.add_argument("--pivot", default="left",
                    choices=["left", "right", "center"],
                    help="which edge of the panel sits on the axis")
    ap.add_argument("--radius-offset", type=float, default=0.0,
                    help="shift panels outward from center by this much")
    ap.add_argument("--curve-steps", type=int, default=48,
                    help="bezier/arc flattening resolution (higher = smoother curves)")
    args = ap.parse_args()

    src = Path(args.svg)

    if src.is_dir():
        def _report(done, total, name):
            print(f"[{done}/{total}] {name}")

        res = convert_folder(
            src, args.obj, count=args.count, thickness=args.thickness,
            pivot=args.pivot, radius_offset=args.radius_offset,
            curve_steps=args.curve_steps,
            progress_callback=_report,
        )
        print(f"\ndone: {len(res['ok'])} converted, {len(res['failed'])} failed")
        for svg_path, err in res["failed"]:
            print(f"  FAILED {svg_path}: {err}")
    else:
        nv, nf = convert_and_save(
            src, args.obj, count=args.count, thickness=args.thickness,
            pivot=args.pivot, radius_offset=args.radius_offset,
            curve_steps=args.curve_steps,
        )
        print(f"wrote {args.obj}: {nv} vertices, {nf} faces")