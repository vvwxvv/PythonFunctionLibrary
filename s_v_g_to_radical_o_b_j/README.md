# SVG To Radical OBJ

Converts SVG vector files into OBJ 3D model files.

## How it works

1. Click the "Select File" button to load your SVG file.
2. Set the extrusion depth and other conversion options.
3. Click the "Convert" button to generate the OBJ model.
4. Choose a save location and export the OBJ file.

## Tips

- Only standard SVG paths are supported; complex filters or bitmap content may not convert.
- Make sure SVG paths are closed before converting, or the model may have gaps.

## Source

- App: SVGToRadicalOBJApp
- Module: SVGToRadicalOBJApp.py

## Dependencies

- PySide6-Essentials>=6.6
- pyinstaller==6.14.2
- pyinstaller-hooks-contrib==2025.5

## Entry

def run(input_dir: str, output_dir: Optional[str] = None, count: int = 8,
        thickness: float = 3.0, pivot: str = "left",
        progress_callback: ProgressCallback = None) -> Dict[str, List[Tuple]]:
    """Convert SVG shape(s) into radial arrays of standing vertical panels.

    Accepts either a single .svg file or a folder. In single-file mode the
    shape is arrayed `count` times around a vertical axis and written to
    `output_dir` (treated as the output .obj path). In folder mode every
    .svg found recursively under `input_dir` is converted into its own
    .obj under `output_dir`, preserving subfolder structure.

    Args:
        input_dir: Path to a single .svg file OR a folder containing SVGs.
        output_dir: Output .obj path (single-file mode) or output folder
            (folder mode). Defaults to the input location.
        count: Number of radial copies to place around the axis (>= 1).
        thickness: Panel thickness in the tangential direction (> 0).
        pivot: Which edge of the panel sits on the axis: "left", "right",
            or "center".
        progress_callback: Optional callable. In single-file mode called as
            progress_callback(percent). In folder mode called as
            progress_callback(done, total, filename).

    Returns:
        A dict with keys "ok" and "failed". "ok" holds tuples of
        (svg_path, obj_path, n_verts, n_faces); "failed" holds tuples of
        (svg_path, error_message). In single-file mode "ok" contains one
        entry and "failed" is empty on success.

    Raises:
        ValueError: If `input_dir` is empty, `count` < 1, `thickness` <= 0,
            `pivot` is invalid, or the input path does not exist.
        RuntimeError: If a required dependency is missing, the output
            directory is not writable, or a single-file conversion fails.
    """
    if not isinstance(input_dir, str) or not input_dir.strip()