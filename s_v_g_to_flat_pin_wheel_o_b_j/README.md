# SVG To Flat Pin Wheel OBJ

Converts an SVG file into a flat pinwheel-style OBJ 3D model.

## How it works

1. Click "Select File" and load your SVG file.
2. Set the blade count and size parameters.
3. Click "Convert" to generate the flat pinwheel model.
4. Click "Export" to save it as an OBJ file.

## Tips

- Only vector SVG is supported; raster images cannot be converted.
- Too many blades can complicate the model; test with a small count first.

## Source

- App: SVGToFlatPinWheelOBJApp
- Module: SVGToFlatPinWheelOBJApp.py

## Dependencies

- PySide6-Essentials>=6.6
- pyinstaller==6.14.2
- pyinstaller-hooks-contrib==2025.5

## Entry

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
    if not src.is_file()