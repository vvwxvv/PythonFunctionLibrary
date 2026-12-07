# OBJ To Wirefram

Converts an OBJ 3D model into a wireframe-style image.

## How it works

1. Click "Select File" and load your OBJ model.
2. Adjust the view and zoom so the model is fully visible.
3. Set the wireframe style, such as line width and color.
4. Click "Export" to save the generated wireframe image.

## Tips

- Only OBJ format is supported; convert other formats first.
- Rendering slows with high-poly models; simplify the model first.

## Source

- App: OBJToWireframApp
- Module: OBJToWireframApp.py

## Dependencies

- PySide6-Essentials>=6.6
- pyinstaller==6.14.2
- pyinstaller-hooks-contrib==2025.5

## Entry

def run(
    obj_path: str,
    output_path: str,
    wire_diameter: float = 0.5,
    sides: int = 8,
    add_joints: bool = True,
    overwrite: bool = True,
    progress_callback: ProgressCallback = None,
) -> str:
    """Convert an OBJ mesh into a wireframe OBJ of cylinders (and joint spheres).

    Reads vertices and faces from ``obj_path``, builds a solid cylinder for
    every unique edge and (optionally) a sphere at every vertex, then writes
    the combined mesh to ``output_path``.

    Args:
        obj_path: Path to the source OBJ file.
        output_path: Path where the wireframe OBJ will be written.
        wire_diameter: Diameter of the wire cylinders and joint spheres.
        sides: Number of radial segments used for cylinders and spheres.
        add_joints: If True, place a sphere at every vertex to close gaps.
        overwrite: If False, raise when ``output_path`` already exists.
        progress_callback: Optional callable receiving integer progress 0..100.

    Returns:
        The absolute path of the written output file as a string.

    Raises:
        ValueError: If inputs are invalid (bad paths, non-positive sizes,
            empty mesh, or output exists while ``overwrite`` is False).
        RuntimeError: If the OBJ file cannot be read or the output cannot be
            written.
    """
    if not isinstance(obj_path, str) or not obj_path:
        raise ValueError("'obj_path' must be a non-empty string.")
    if not isinstance(output_path, str) or not output_path:
        raise ValueError("'output_path' must be a non-empty string.")
    if not isinstance(wire_diameter, (int, float)) or wire_diameter <= 0:
        raise ValueError("'wire_diameter' must be a positive number.")
    if not isinstance(sides, int) or isinstance(sides, bool) or sides < 3:
        raise ValueError("'sides' must be an integer >= 3.")

    src = Path(obj_path).resolve()
    if not src.is_file()