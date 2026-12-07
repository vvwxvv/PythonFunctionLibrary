# SVG To3 View OBJ

Converts SVG vector graphics into an OBJ 3D model you can view in three orthographic views.

## How it works

1. Click "Select File" and load your SVG file.
2. Set the extrusion thickness and scale options.
3. Click "Convert" to generate the 3D model.
4. Rotate and zoom in the three views to inspect the result.
5. Click "Export" to save the OBJ file.

## Tips

- Only closed-path SVGs are supported; open paths may not extrude correctly.
- Complex graphics slow conversion; simplify path nodes first.
- Check all three views before exporting; OBJ does not keep original colors.

## Source

- App: SVGTo3ViewOBJApp
- Module: SVGTo3ViewOBJApp.py

## Dependencies

- PySide6-Essentials>=6.6
- pyinstaller==6.14.2
- pyinstaller-hooks-contrib==2025.5

## Entry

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
    if not front_path.is_file()