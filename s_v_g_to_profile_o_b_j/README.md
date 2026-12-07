# SVG To Profile OBJ

Converts SVG vector graphics into extrudable profile OBJ 3D models.

## How it works

1. Click the "Select File" button to load your SVG file.
2. Set the extrusion thickness and scale parameters.
3. Click the "Convert" button to generate the profile model.
4. Click "Export" to save it as an OBJ file.

## Tips

- Only closed-path SVGs are supported; open paths may not extrude correctly.
- Complex shapes increase processing time; simplify path nodes first.

## Source

- App: SVGToProfileOBJApp
- Module: SVGToProfileOBJApp.py

## Dependencies

- PySide6-Essentials>=6.6
- pyinstaller==6.14.2
- pyinstaller-hooks-contrib==2025.5

## Entry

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
    if not isinstance(profile_svg, (str, Path))