from pathlib import Path
from typing import Callable, List, Optional

from PIL import Image

ICO_SIZES = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
ICNS_SIZES = [16, 32, 64, 128, 256, 512, 1024]
IMAGE_EXTS = {
    ".jpg", ".jpeg", ".jfif", ".png", ".bmp", ".gif", ".webp", ".tif",
    ".tiff", ".ppm", ".pgm", ".tga", ".dib", ".jp2", ".pcx", ".ico",
}
_RESAMPLE = getattr(Image, "Resampling", Image).LANCZOS


def _square(img: Image.Image, size: int) -> Image.Image:
    """Fit image into a transparent square canvas."""
    im = img.convert("RGBA")
    im.thumbnail((size, size), _RESAMPLE)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.paste(im, ((size - im.width) // 2, (size - im.height) // 2), im)
    return canvas


def _save_ico(img: Image.Image, dst: Path, size: int = 256) -> None:
    _square(img, size).save(str(dst), format="ICO", sizes=[(size, size)])


def _save_icns(img: Image.Image, dst: Path) -> None:
    try:
        from icnsutil import IcnsFile
    except ImportError as exc:
        raise RuntimeError(
            "icnsutil is required for ICNS output. Install it with: pip install icnsutil"
        ) from exc

    import io

    icns = IcnsFile()
    for key, size in (("icp4", 16), ("icp5", 32), ("icp6", 48),
                      ("ic07", 128), ("ic08", 256), ("ic09", 512), ("ic10", 1024)):
        buf = io.BytesIO()
        _square(img, size).save(buf, format="PNG")
        icns.add_media(key=key, data=buf.getvalue())
    icns.write(str(dst))


def convert_images(
    input_file: str = "",
    input_dir: str = "",
    output_format: str = "ico",
    output_dir: str = "",
    icon_size: int = 256,
    progress_callback: Optional[Callable[[int], None]] = None,
) -> List[str]:
    """Convert a single image OR every image in a folder into .ico/.icns icons."""
    fmt = str(output_format or "").strip().lower().lstrip(".")
    if fmt not in ("ico", "icns"):
        raise ValueError(
            f"Unsupported output format '{output_format}'. Use 'ico' or 'icns'."
        )
    out_ext = "." + fmt

    src_file = str(input_file or "").strip()
    src_dir = str(input_dir or "").strip()

    if src_file:
        single = Path(src_file).expanduser().resolve()
        if not single.is_file():
            raise ValueError(f"Not a file: {src_file}")
        root = single.parent
        sources = [single]
    elif src_dir:
        root = Path(src_dir).expanduser().resolve()
        if not root.is_dir():
            raise ValueError(f"Not a directory: {src_dir}")
        sources = [f for f in sorted(root.rglob("*"))
                   if f.is_file() and f.suffix.lower() in IMAGE_EXTS]
    else:
        raise ValueError("Pick a single image or a folder first.")

    out_root = Path(output_dir).expanduser().resolve() if str(output_dir).strip() else root
    out_root.mkdir(parents=True, exist_ok=True)

    if src_dir:
        sources = [p for p in sources
                   if p.suffix.lower() != out_ext
                   and not (out_root != root and out_root in p.parents)]

    if not sources:
        raise ValueError("No supported image files found.")

    total = len(sources)
    results: List[str] = []
    errors: List[str] = []

    for idx, src in enumerate(sources, 1):
        try:
            rel = src.relative_to(root)
        except ValueError:
            rel = Path(src.name)

        dst = out_root / rel.parent / (src.stem + out_ext)
        if dst == src:
            dst = out_root / rel.parent / (src.stem + "_converted" + out_ext)

        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            with Image.open(src) as img:
                img.seek(0)
                if fmt == "ico":
                    _save_ico(img, dst, int(icon_size))
                else:
                    _save_icns(img, dst)
            results.append(f"OK   {src} -> {dst}")
        except Exception as exc:
            errors.append(f"{src}: {exc}")

        if progress_callback:
            progress_callback(int(idx * 100 / total))

    if errors:
        detail = "; ".join(errors[:3])
        more = f" (+{len(errors) - 3} more)" if len(errors) > 3 else ""
        raise RuntimeError(
            f"{len(errors)} of {total} image(s) failed to convert: {detail}{more}"
        )

    return results
