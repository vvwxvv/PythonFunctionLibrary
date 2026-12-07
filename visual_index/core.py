import math
import os
from types import MappingProxyType
from typing import Callable, List, Optional, Tuple

from PIL import Image

DEFAULT_WIDTH = 1920
DEFAULT_HEIGHT = 1080
DEFAULT_ORIENTATION = "horizontal"
DEFAULT_MIN_CELL_SIZE = 200
DEFAULT_MARGIN = 10
DEFAULT_BG_COLOR = (255, 255, 255)
DEFAULT_QUALITY = 95

SUPPORTED_EXTENSIONS = (".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tiff", ".webp")

_COLOR_NAMES = MappingProxyType({
    "white": (255, 255, 255),
    "black": (0, 0, 0),
    "red": (255, 0, 0),
    "green": (0, 255, 0),
    "blue": (0, 0, 255),
    "gray": (128, 128, 128),
    "grey": (128, 128, 128),
    "yellow": (255, 255, 0),
    "cyan": (0, 255, 255),
    "magenta": (255, 0, 255),
})

_FORMAT_MAP = MappingProxyType({
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".png": "PNG",
    ".gif": "GIF",
    ".bmp": "BMP",
    ".tiff": "TIFF",
    ".webp": "WEBP",
})


def _parse_color(color_str: str) -> Tuple[int, int, int]:
    """Parse a color string into an (R, G, B) tuple.

    Args:
        color_str: Color as '#RRGGBB', '#RGB', 'R,G,B', or a common color name.

    Returns:
        The parsed (R, G, B) tuple.

    Raises:
        ValueError: If the input is not a string or is not a recognized color.
    """
    if not isinstance(color_str, str):
        raise ValueError("bg_color must be a string.")
    text = color_str.strip()
    if text.startswith("#"):
        hex_str = text.lstrip("#")
        if len(hex_str) == 6:
            try:
                return tuple(int(hex_str[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
            except ValueError:
                raise ValueError(f"Invalid hex color: '{color_str}'")
        if len(hex_str) == 3:
            try:
                return tuple(int(c * 2, 16) for c in hex_str)  # type: ignore[return-value]
            except ValueError:
                raise ValueError(f"Invalid hex color: '{color_str}'")
        raise ValueError(f"Invalid hex color: '{color_str}'")
    if "," in text:
        parts = text.split(",")
        if len(parts) == 3:
            try:
                rgb = tuple(int(p.strip()) for p in parts)
            except ValueError:
                raise ValueError(f"Invalid RGB color: '{color_str}'")
            if all(0 <= c <= 255 for c in rgb):
                return rgb  # type: ignore[return-value]
            raise ValueError(f"RGB values must be 0-255: '{color_str}'")
        raise ValueError(f"Invalid RGB color: '{color_str}'")
    name = text.lower()
    if name in _COLOR_NAMES:
        return _COLOR_NAMES[name]
    raise ValueError(f"Unrecognized color: '{color_str}'")


def _parse_aspect_ratio(ratio_str: str) -> Tuple[int, int]:
    """Parse a 'W:H' aspect ratio string into an integer tuple.

    Args:
        ratio_str: Aspect ratio formatted as 'width:height', e.g. '16:9'.

    Returns:
        A (width, height) integer tuple.

    Raises:
        ValueError: If the format is invalid or the parts are not positive integers.
    """
    if not isinstance(ratio_str, str):
        raise ValueError("aspect_ratio must be a string like '16:9'.")
    parts = ratio_str.split(":")
    if len(parts) != 2:
        raise ValueError("Aspect ratio must be formatted as 'width:height', e.g. '16:9'.")
    try:
        w, h = int(parts[0]), int(parts[1])
    except ValueError:
        raise ValueError("Aspect ratio parts must be integers, e.g. '16:9'.")
    if w <= 0 or h <= 0:
        raise ValueError("Aspect ratio parts must be positive integers.")
    return (w, h)


def _compute_auto_size(
    num_images: int,
    min_cell_size: int,
    margin: int,
    target_aspect: Tuple[int, int],
) -> Tuple[int, int]:
    """Compute the smallest canvas that fits all images near the target aspect.

    Args:
        num_images: Number of images to place.
        min_cell_size: Minimum width/height of each cell in pixels.
        margin: Gap between cells in pixels.
        target_aspect: Desired (width, height) ratio.

    Returns:
        The chosen (width, height) canvas size.
    """
    target_w, target_h = target_aspect
    target_ratio = target_w / target_h
    best_area = float("inf")
    best_size = (DEFAULT_WIDTH, DEFAULT_HEIGHT)

    for cols in range(1, num_images + 1):
        rows = math.ceil(num_images / cols)
        min_width = cols * min_cell_size + (cols - 1) * margin
        min_height = rows * min_cell_size + (rows - 1) * margin

        cur_ratio = min_width / min_height
        if cur_ratio > target_ratio:
            width = min_width
            height = max(min_height, width / target_ratio)
        else:
            height = min_height
            width = max(min_width, height * target_ratio)

        width = math.ceil(width)
        height = math.ceil(height)

        area = width * height
        if area < best_area:
            best_area = area
            best_size = (width, height)

    return best_size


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
    if not isinstance(folder_path, str) or not folder_path.strip():
        raise ValueError("folder_path must be a non-empty string.")
    if not os.path.isdir(folder_path):
        raise ValueError(f"Folder does not exist: {folder_path}")

    if not isinstance(orientation, str):
        raise ValueError("orientation must be 'horizontal' or 'vertical'.")
    orientation = orientation.lower()
    if orientation not in ("horizontal", "vertical"):
        raise ValueError("orientation must be 'horizontal' or 'vertical'.")
    if not isinstance(min_cell_size, int) or min_cell_size <= 0:
        raise ValueError("min_cell_size must be a positive integer.")
    if not isinstance(margin, int) or margin < 0:
        raise ValueError("margin must be a non-negative integer.")
    if not isinstance(quality, int) or not (1 <= quality <= 100):
        raise ValueError("quality must be an integer between 1 and 100.")
    if output_width is not None and (not isinstance(output_width, int) or output_width <= 0):
        raise ValueError("output_width must be a positive integer.")
    if output_height is not None and (not isinstance(output_height, int) or output_height <= 0):
        raise ValueError("output_height must be a positive integer.")

    if not auto_size and ((output_width is None) != (output_height is None)):
        raise ValueError(
            "When auto_size is False, provide both output_width and output_height "
            "(or neither to use the defaults)."
        )

    parsed_bg = _parse_color(bg_color)
    parsed_aspect = _parse_aspect_ratio(aspect_ratio)

    image_files: List[str] = []
    for name in os.listdir(folder_path):
        if name.lower().endswith(SUPPORTED_EXTENSIONS):
            full = os.path.join(folder_path, name)
            if os.path.isfile(full):
                image_files.append(full)
    image_files.sort()

    if not image_files:
        raise ValueError("No supported image files found in the folder.")

    images: List[Image.Image] = []
    skipped: List[str] = []
    for path in image_files:
        try:
            with Image.open(path) as img:
                img.load()
                images.append(img.copy())
        except Exception:
            skipped.append(os.path.basename(path))

    if not images:
        raise ValueError("No valid images could be loaded.")

    n = len(images)

    if orientation == "vertical":
        if auto_size:
            parsed_aspect = (parsed_aspect[1], parsed_aspect[0])
        elif output_width is not None and output_height is not None:
            output_width, output_height = output_height, output_width

    if auto_size:
        output_width, output_height = _compute_auto_size(
            num_images=n,
            min_cell_size=min_cell_size,
            margin=margin,
            target_aspect=parsed_aspect,
        )
    else:
        if output_width is None:
            output_width = DEFAULT_WIDTH
        if output_height is None:
            output_height = DEFAULT_HEIGHT

    best_cols = 1
    best_rows = n
    best_score = -1.0

    for cols in range(1, n + 1):
        rows = math.ceil(n / cols)
        cell_w = (output_width - (cols - 1) * margin) / cols
        cell_h = (output_height - (rows - 1) * margin) / rows

        if cell_w < min_cell_size or cell_h < min_cell_size:
            continue

        score = min(cell_w, cell_h) - abs(cols - rows) * 0.1
        if score > best_score:
            best_score = score
            best_cols = cols
            best_rows = rows

    if best_score < 0:
        raise ValueError(
            f"Canvas ({output_width}x{output_height}) is too small to fit {n} "
            f"images with each cell at least {min_cell_size}px."
        )

    cols, rows = best_cols, best_rows
    cell_w = int((output_width - (cols - 1) * margin) / cols)
    cell_h = int((output_height - (rows - 1) * margin) / rows)

    canvas = Image.new("RGB", (output_width, output_height), parsed_bg)

    x, y = 0, 0
    for idx, img in enumerate(images):
        thumb = img.copy()
        thumb.thumbnail((cell_w, cell_h), Image.Resampling.LANCZOS)

        offset_x = (cell_w - thumb.width) // 2
        offset_y = (cell_h - thumb.height) // 2
        canvas.paste(thumb, (x + offset_x, y + offset_y))

        x += cell_w + margin
        if (idx + 1) % cols == 0:
            x = 0
            y += cell_h + margin

        if progress_callback is not None:
            progress_callback(int((idx + 1) / n * 100))

    if output_file is None:
        output_file = os.path.join(folder_path, "image_grid.png")

    out_dir = os.path.dirname(output_file)
    if out_dir and not os.path.exists(out_dir):
        os.makedirs(out_dir, exist_ok=True)

    if not overwrite and os.path.exists(output_file):
        raise FileExistsError(f"Output file already exists and overwrite is disabled: {output_file}")

    ext = os.path.splitext(output_file)[1].lower()
    save_format = _FORMAT_MAP.get(ext, "PNG")
    save_kwargs = {"format": save_format}
    if save_format in ("JPEG", "WEBP"):
        save_kwargs["quality"] = max(1, min(100, quality))
    if save_format == "PNG":
        save_kwargs["optimize"] = True

    try:
        canvas.save(output_file, **save_kwargs)
    except Exception as exc:
        raise RuntimeError(f"Failed to save output file: {exc}") from exc

    return os.path.abspath(output_file)
