# Web Capture

WebCaptureApp helps you quickly capture web page content and save it as an image.

## How it works

1. Enter the web page address you want to capture.
2. Select the capture area, such as full page or visible region.
3. Click the "Capture" button to start.
4. Choose a save location and export the image.

## Tips

- Wait for the page to finish loading before capturing to avoid missing content.
- Very long pages may take longer to capture, so please be patient.

## Source

- App: WebCaptureApp
- Module: WebCaptureApp.py

## Dependencies

- PySide6-Essentials>=6.6
- pyinstaller==6.14.2
- pyinstaller-hooks-contrib==2025.5

## Entry

def run(
    url: str,
    output_dir: str,
    full_page: bool = True,
    headless: bool = True,
    width: int = 1920,
    height: int = 1080,
    scale: int = 1,
    dismiss_consent: bool = True,
    settle: float = 1.2,
    max_scrolls: int = 80,
    filename: Optional[str] = None,
    overwrite: bool = False,
    progress_callback: Optional[Callable[[int], None]] = None,
) -> str:
    """Capture a screenshot of a web page as a real visitor would see it.

    Loads the URL in headless Chrome, waits for fonts and images, scrolls the
    page to trigger lazy-loaded media and scroll-reveal animations, then saves
    a PNG (full-page by default) to ``output_dir``.

    Intentional side effects: this function launches a real Chrome instance
    and injects CSS/JS into the loaded page's DOM (killing animations,
    forcing lazy media to load, revealing scroll-triggered elements, and
    dismissing consent banners). These mutations are confined to the
    throwaway browser session created for this call; the driver is always
    torn down before returning.

    Args:
        url: The http(s) URL to capture. Must be a non-empty string.
        output_dir: Directory where the PNG will be written. Created if missing.
        full_page: Capture the entire scrollable page (True) or just the
            viewport (False).
        headless: Run Chrome in new headless mode. Set False to watch the run.
        width: Viewport width in CSS pixels.
        height: Viewport height in CSS pixels.
        scale: Device scale factor (1 = normal, 2 = retina).
        dismiss_consent: Attempt to click cookie/consent banners before capture.
        settle: Seconds to wait after scrolling for late content to arrive.
        max_scrolls: Upper bound on scroll steps (guards infinite-scroll pages).
        filename: Optional output file name. Defaults to
            ``{domain}_web_capture.png``.
        overwrite: Allow replacing an existing file at the target path.
        progress_callback: Optional callable receiving integer percentages
            (0..100) as the capture advances.

    Returns:
        The absolute path to the saved PNG file.

    Raises:
        ValueError: If ``url`` is empty/not a string, ``output_dir`` is invalid,
            dimensions are non-positive, the URL has no usable domain and no
            ``filename`` is given, or the target file exists and ``overwrite``
            is False.
        RuntimeError: If Chrome cannot be started, the page cannot be loaded,
            or the resulting screenshot is empty.
    """
    if not isinstance(url, str) or not url.strip()