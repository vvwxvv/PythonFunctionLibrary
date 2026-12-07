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

If your SVGs use a different orientation, flip via the flip_* args.

Dependencies:
    pip install svgelements shapely numpy pillow scikit-image
"""

from pathlib import Path
from typing import Callable, Optional, Tuple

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


def _flatten_path_segments(segments, steps: int = 24):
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


def _load_silhouette(svg_path, curve_steps: int = 24):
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
def _rasterize(geom, u_range, v_range, n_u: int, n_v: int,
               flip_u: bool = False, flip_v: bool = False) -> np.ndarray:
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
def _convert(
    front_svg,
    top_svg=None,
    right_svg=None,
    left_svg=None,
    resolution: int = 96,
    curve_steps: int = 24,
    flip_top_y: bool = False,
    flip_front_y: bool = True,
    flip_side_y: bool = True,
    flip_left_u: bool = True,
) -> Tuple[np.ndarray, np.ndarray]:
    """Carve a voxel visual-hull from up to 4 orthographic silhouettes.
    Returns (vertices Nx3 float array, faces Mx3 int array)."""
    front_geom = _load_silhouette(front_svg, curve_steps)
    if front_geom is None:
        raise ValueError(f"no fillable shapes found in {front_svg}")

    top_geom = _load_silhouette(top_svg, curve_steps) if top_svg else None
    right_geom = _load_silhouette(right_svg, curve_steps) if right_svg else None
    left_geom = _load_silhouette(left_svg, curve_steps) if left_svg else None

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
    mask_top = _rasterize(top_geom, x_range, y_range, nx, ny,
                          flip_v=flip_top_y) if top_geom is not None else None
    mask_front = _rasterize(front_geom, x_range, z_range, nx, nz,
                            flip_v=flip_front_y)
    mask_right = _rasterize(right_geom, y_range, z_range, ny, nz,
                            flip_v=flip_side_y) if right_geom is not None else None
    mask_left = _rasterize(left_geom, y_range, z_range, ny, nz,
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


def _write_obj(verts: np.ndarray, faces: np.ndarray, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(dst, "w", encoding="utf-8") as f:
        f.write("# generated by views_to_obj.py (visual-hull reconstruction)\n")
        for x, y, z in verts:
            f.write(f"v {x:.6f} {y:.6f} {z:.6f}\n")
        for a, b, c in faces:
            f.write(f"f {a + 1} {b + 1} {c + 1}\n")


def run(
    front_svg: str,
    output_path: str,
    top_svg: Optional[str] = None,
    right_svg: Optional[str] = None,
    left_svg: Optional[str] = None,
    resolution: int = 96,
    curve_steps: int = 24,
    flip_top_y: bool = False,
    flip_front_y: bool = True,
    flip_side_y: bool = True,
    flip_left_u: bool = True,
    overwrite: bool = False,
    progress_callback: Optional[Callable[[int], None]] = None,
) -> Tuple[int, int]:
    """Reconstruct an approximate solid OBJ from orthographic SVG silhouettes.

    Carves a voxel visual hull from the front silhouette plus at least one of
    top / right / left, extracts a surface mesh via marching cubes, and writes
    it to ``output_path`` as a Wavefront OBJ file.

    Args:
        front_svg: Path to the front-view SVG silhouette (required).
        output_path: Destination path for the generated ``.obj`` file.
        top_svg: Optional path to the top-view SVG silhouette.
        right_svg: Optional path to the right-side SVG silhouette.
        left_svg: Optional path to the left-side SVG silhouette.
        resolution: Voxel count along the longest world axis; other axes are
            scaled proportionally to keep voxels cubical. Must be >= 2.
        curve_steps: Number of line segments used to flatten each SVG curve.
        flip_top_y: Flip the top view vertically before carving.
        flip_front_y: Flip the front view vertically before carving.
        flip_side_y: Flip the side views vertically before carving.
        flip_left_u: Mirror the left view horizontally before carving.
        overwrite: If False, raise when ``output_path`` already exists.
        progress_callback: Optional callable receiving integer progress
            percentages in the range 0..100.

    Returns:
        A tuple ``(vertex_count, face_count)`` describing the written mesh.

    Raises:
        ValueError: If inputs are invalid, no fillable shapes are found, the
            views do not overlap in 3D, or the output exists and ``overwrite``
            is False.
        RuntimeError: If a required third-party dependency is unavailable or
            the mesh cannot be extracted.
    """
    # ---- validate inputs ----
    if not isinstance(front_svg, str) or not front_svg:
        raise ValueError("front_svg must be a non-empty path string.")
    if not isinstance(output_path, str) or not output_path:
        raise ValueError("output_path must be a non-empty path string.")
    if not isinstance(resolution, int) or resolution < 2:
        raise ValueError("resolution must be an integer >= 2.")
    if not isinstance(curve_steps, int) or curve_steps < 1:
        raise ValueError("curve_steps must be an integer >= 1.")

    front_path = Path(front_svg)
    if not front_path.is_file():
        raise ValueError(f"front_svg does not exist: {front_svg}")

    for label, p in (("top_svg", top_svg), ("right_svg", right_svg),
                     ("left_svg", left_svg)):
        if p is not None:
            if not isinstance(p, str) or not p:
                raise ValueError(f"{label} must be a non-empty path string.")
            if not Path(p).is_file():
                raise ValueError(f"{label} does not exist: {p}")

    dst = Path(output_path)
    if dst.exists() and not overwrite:
        raise ValueError(
            f"output file already exists: {output_path} "
            "(pass overwrite=True to replace it)"
        )

    if progress_callback is not None:
        progress_callback(10)

    # ---- carve ----
    try:
        verts, faces = _convert(
            front_svg,
            top_svg=top_svg,
            right_svg=right_svg,
            left_svg=left_svg,
            resolution=resolution,
            curve_steps=curve_steps,
            flip_top_y=flip_top_y,
            flip_front_y=flip_front_y,
            flip_side_y=flip_side_y,
            flip_left_u=flip_left_u,
        )
    except ValueError:
        raise
    except ImportError as exc:
        raise RuntimeError(
            f"missing dependency for mesh reconstruction: {exc}"
        ) from exc
    except Exception as exc:
        raise RuntimeError(
            f"failed to reconstruct mesh from silhouettes: {exc}"
        ) from exc

    if progress_callback is not None:
        progress_callback(80)

    # ---- write ----
    try:
        _write_obj(verts, faces, dst)
    except OSError as exc:
        raise RuntimeError(f"failed to write OBJ to {output_path}: {exc}") from exc

    if progress_callback is not None:
        progress_callback(100)

    return int(len(verts)), int(len(faces))
