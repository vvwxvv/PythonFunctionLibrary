# Visual Index

VisualIndexApp helps you quickly build and browse a visual index so your content is easy to see at a glance.

## How it works

1. Select the files or folder you want to index.
2. Click the "Generate Index" button to start processing.
3. Browse the generated visual index results.
4. Click any item to view its details.

## Tips

- Processing takes longer with more files, so please wait patiently.
- The index depends on the original files; regenerate it after moving files.

## Source

- App: VisualIndexApp
- Module: VisualIndexApp.py

## Dependencies

- PySide6-Essentials>=6.6
- pyinstaller==6.14.2
- pyinstaller-hooks-contrib==2025.5

## Entry

def run(
    folder_path: str,
    output_width: Optional[int] = None,
    output_height: Optional[int] = None,
    orientation: str = DEFAULT_ORIENTATION,
    min_cell_size: int = DEFAULT_MIN_CELL_SIZE,
    margin: int = DEFAULT_MARGIN,
    bg_color: str = "#FFFFFF",
    output_file: Optional[str] = None,
    auto_size: bool = False,
    quality: int = DEFAULT_QUALITY,
    aspect_ratio: str = "16:9",
    overwrite: bool = True,
    progress_callback: Optional[Callable[[int], None]] = None,
) -> str:
    """Build a self-adaptive thumbnail grid image from a folder of images.

    Reads every supported image in ``folder_path``, lays them out on a canvas
    that fits the page, and writes the result to ``output_file``.

    Args:
        folder_path: Directory containing the source images.
        output_width: Canvas width in pixels; ignored when ``auto_size`` is True.
        output_height: Canvas height in pixels; ignored when ``auto_size`` is True.
        orientation: 'horizontal' or 'vertical' (swaps width/height).
        min_cell_size: Minimum width and height of each thumbnail cell in pixels.
        margin: Gap between cells in pixels.
        bg_color: Background color as '#RRGGBB', '#RGB', 'R,G,B', or a color name.
        output_file: Output path; defaults to ``folder_path/image_grid.png``.
        auto_size: When True, compute the optimal canvas size automatically.
        quality: JPEG/WEBP save quality (1-100).
        aspect_ratio: Target 'width:height' ratio used when ``auto_size`` is True.
        overwrite: When False, raise if the output file already exists.
        progress_callback: Optional callback receiving progress as 0-100.

    Returns:
        The absolute path of the written output file.

    Raises:
        ValueError: If inputs are invalid, no images are found, or the canvas
            is too small to fit the images. Also raised when ``auto_size`` is
            False and exactly one of ``output_width``/``output_height`` is
            provided (the other would otherwise silently default, producing an
            unintended aspect ratio).
        FileExistsError: If the output exists and ``overwrite`` is False.
        RuntimeError: If the output file cannot be written.
    """
    if not isinstance(folder_path, str) or not folder_path.strip()