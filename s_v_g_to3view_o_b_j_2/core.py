# -*- coding: utf-8 -*-
"""
views_to_obj.py

Reconstruct an approximate solid 3D model (OBJ) from up to four orthographic
SVG silhouettes: top, front, right side, left side. Uses classic
"shape from silhouette" / visual-hull carving: a voxel grid is carved down
to only the voxels consistent with every silhouette provided, then a
surface mesh is extracted from what's left (marching cubes).

WHAT THIS CAN AND CAN'T DO
---------------------------
This produces the visual hull implied by the silhouettes: the largest solid
whose outline matches every view given. Exact for boxy/convex-ish shapes,
a good approximation for most product/character-blockout shapes. It CANNOT
recover concavities invisible in every silhouette (a dimple on a face that
looks flat from all cameras) — that information simply isn't in outlines.

Coordinate convention (typical blueprint/turnaround layout):
    top.svg    -> image X = world X (width), image Y (down) = world Y (depth)
    front.svg  -> image X = world X (width), image Y (down) = world Z (height, inverted)
    right.svg  -> image X = world Y (depth), image Y (down) = world Z (height, inverted)
    left.svg   -> same plane as right, mirrored left-right

If your SVGs use a different orientation, flip via the flip_* args in
convert().

Dependencies:
    pip install svgelements shapely numpy pillow scikit-image
"""

from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
from svgelements import SVG
from shapely.geometry import Polygon
from shapely.ops import unary_union
from skimage import measure


# --------------------------------------------------------------------------
# SVG -> silhouette geometry (curve flattening + same-shape hole resolution)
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
    """Parse an SVG -> single shapely geometry of all filled shapes, with
    same-shape holes resolved. Returns None if nothing fillable is found."""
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
# rasterize a silhouette onto an (n_u, n_v) boolean grid over world ranges
# --------------------------------------------------------------------------
def rasterize(geom, u_range, v_range, n_u, n_v, flip_u=False, flip_v=False):
    u0, u1 = u_range
    v0, v1 = v_range
    img = Image.new("L", (n_u, n_v), 0)
    draw = ImageDraw.Draw(img)

    def to_px(x, y):
        px = (x - u0) / (u1 - u0) * (n_u - 1) if u1 > u0 else 0
        py = (y - v0) / (v1 - v0) * (n_v - 1) if v1 > v0 else 0
        if flip_u:
            px = (n_u - 1) - px
        if flip_v:
            py = (n_v - 1) - py
        return px, py

    polys = [geom] if geom.geom_type == "Polygon" else list(geom.geoms)
    for poly in polys:
        ext = [to_px(x, y) for x, y in poly.exterior.coords]
        draw.polygon(ext, fill=255)
        for interior in poly.interiors:
            hole = [to_px(x, y) for x, y in interior.coords]
            draw.polygon(hole, fill=0)

    arr = (np.array(img) > 127).T  # PIL array is [v,u]; transpose -> [u,v]
    return arr


# --------------------------------------------------------------------------
# main carve + mesh pipeline
# --------------------------------------------------------------------------
def convert(
    front_svg,
    top_svg=None,
    right_svg=None,
    left_svg=None,
    resolution=96,
    curve_steps=24,
    flip_top_y=False,
    flip_front_y=True,
    flip_side_y=True,
    flip_left_u=True,
):
    """
    Carve a voxel visual-hull from up to 4 orthographic silhouettes.
    Returns (vertices Nx3 float array, faces Mx3 int array).

    front_svg is required; at least one more view is required for a real
    3D shape. resolution = voxel count along the longest world axis
    (others scaled proportionally to keep cubical voxels).
    """
    front_geom = load_silhouette(front_svg, curve_steps)
    if front_geom is None:
        raise ValueError(f"no fillable shapes found in {front_svg}")

    top_geom = load_silhouette(top_svg, curve_steps) if top_svg else None
    right_geom = load_silhouette(right_svg, curve_steps) if right_svg else None
    left_geom = load_silhouette(left_svg, curve_steps) if left_svg else None

    if top_geom is None and right_geom is None and left_geom is None:
        raise ValueError(
            "need at least one more view besides front to build a 3D shape"
        )

    # ---- world axis ranges ----
    fx0, fy0, fx1, fy1 = front_geom.bounds
    x_range = (fx0, fx1)

    if top_geom is not None:
        tx0, ty0, tx1, ty1 = top_geom.bounds
        x_range = (min(x_range[0], tx0), max(x_range[1], tx1))
        y_range = (ty0, ty1)
    else:
        y_range = (0, fx1 - fx0)  # no top view: guess a square depth

    side_geom = right_geom if right_geom is not None else left_geom
    if side_geom is not None:
        sx0, sy0, sx1, sy1 = side_geom.bounds
        if top_geom is not None:
            y_range = (min(y_range[0], sx0), max(y_range[1], sx1))
        else:
            y_range = (sx0, sx1)
        z_range = (min(fy0, sy0), max(fy1, sy1))
    else:
        z_range = (fy0, fy1)

    # ---- voxel grid sizing (proportional to world extents) ----
    span_x = x_range[1] - x_range[0] or 1.0
    span_y = y_range[1] - y_range[0] or 1.0
    span_z = z_range[1] - z_range[0] or 1.0
    longest = max(span_x, span_y, span_z)
    nx = max(2, round(resolution * span_x / longest))
    ny = max(2, round(resolution * span_y / longest))
    nz = max(2, round(resolution * span_z / longest))

    # ---- rasterize each available view into the shared grid ----
    mask_top = rasterize(top_geom, x_range, y_range, nx, ny,
                         flip_v=flip_top_y) if top_geom is not None else None
    mask_front = rasterize(front_geom, x_range, z_range, nx, nz,
                           flip_v=flip_front_y)
    mask_right = rasterize(right_geom, y_range, z_range, ny, nz,
                           flip_v=flip_side_y) if right_geom is not None else None
    mask_left = rasterize(left_geom, y_range, z_range, ny, nz,
                          flip_u=flip_left_u, flip_v=flip_side_y) if left_geom is not None else None

    # ---- carve: voxel kept only if consistent with every provided view ----
    occ = np.ones((nx, ny, nz), dtype=bool)
    occ &= mask_front[:, None, :]
    if mask_top is not None:
        occ &= mask_top[:, :, None]
    if mask_right is not None and mask_left is not None:
        occ &= (mask_right[None, :, :] & mask_left[None, :, :])
    elif mask_right is not None:
        occ &= mask_right[None, :, :]
    elif mask_left is not None:
        occ &= mask_left[None, :, :]

    if not occ.any():
        raise ValueError(
            "the views don't overlap in 3D — check they're drawn to a "
            "consistent scale/alignment, or try the flip_* options"
        )

    # pad with an empty voxel border so marching_cubes closes the surface
    padded = np.pad(occ, 1, mode="constant", constant_values=False)
    verts, faces, _normals, _values = measure.marching_cubes(
        padded.astype(np.float32), level=0.5
    )

    verts = verts - 1.0  # undo padding offset
    verts[:, 0] = x_range[0] + verts[:, 0] / max(nx - 1, 1) * span_x
    verts[:, 1] = y_range[0] + verts[:, 1] / max(ny - 1, 1) * span_y
    verts[:, 2] = z_range[0] + verts[:, 2] / max(nz - 1, 1) * span_z

    return verts, faces


def write_obj(verts, faces, dst):
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(dst, "w", encoding="utf-8") as f:
        f.write("# generated by views_to_obj.py (visual-hull reconstruction)\n")
        for x, y, z in verts:
            f.write(f"v {x:.6f} {y:.6f} {z:.6f}\n")
        for a, b, c in faces:
            f.write(f"f {a + 1} {b + 1} {c + 1}\n")


def convert_and_save(front_svg, output_path, top_svg=None, right_svg=None,
                     left_svg=None, resolution=96, progress_callback=None, **kw):
    if progress_callback:
        progress_callback(10)
    verts, faces = convert(front_svg, top_svg, right_svg, left_svg,
                           resolution=resolution, **kw)
    if progress_callback:
        progress_callback(80)
    write_obj(verts, faces, output_path)
    if progress_callback:
        progress_callback(100)
    return len(verts), len(faces)