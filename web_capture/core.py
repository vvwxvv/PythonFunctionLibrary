"""
Web Capture backend – Selenium + Chrome.

Goal: the saved PNG should look like what a real visitor sees after the page
has finished loading and they have scrolled through it once.

Why the old version produced mostly-blank images:
  1. `driver.get_full_page_screenshot_as_file()` is a *Firefox-only* API.
     On Chrome it raised AttributeError and always fell through to the
     window-resize fallback.
  2. The resize fallback fights Chrome's window-height cap and re-lays-out the
     page, so scroll-triggered content never fires and you get white space.
  3. Old `--headless` (not `--headless=new`) renders many modern sites blank or
     unstyled, and gets bot-blocked more often.
  4. Nothing forced lazy-loaded images or scroll-reveal animations (AOS, GSAP,
     Lenis, IntersectionObserver fade-ins) to resolve. Gallery sites are almost
     entirely built out of those, hence the empty rectangles.

What this version does instead:
  - `--headless=new` + real user-agent + automation flags stripped.
  - Waits for readyState, web fonts, and images to actually decode.
  - Slow-scrolls the whole page (handling pages that grow while scrolling),
     forcing lazy `data-src` / `data-srcset` / `data-bg` to real sources.
  - Force-settles scroll-reveal elements to their visible end state and kills
    animations/transitions so nothing is captured mid-fade.
  - True full-page capture via CDP `Page.captureScreenshot` with
    `captureBeyondViewport`, plus a scroll-and-stitch fallback (Pillow) for
    pages taller than Chrome's ~16384px texture limit.

Side effects: this function drives a real Chrome instance and mutates the
loaded page's DOM (injected CSS/JS). Each call creates and tears down its own
driver, so no browser state leaks between calls.
"""

from __future__ import annotations

import base64
import io
import logging
import math
import os
import time
from contextlib import contextmanager
from typing import Callable, Iterator, Optional
from urllib.parse import urlparse

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.support.ui import WebDriverWait
from selenium.common.exceptions import TimeoutException, WebDriverException
from webdriver_manager.chrome import ChromeDriverManager

try:
    from PIL import Image
    _HAS_PIL = True
except ImportError:  # stitching fallback unavailable, everything else works
    _HAS_PIL = False


logger = logging.getLogger(__name__)

# Chrome cannot allocate a single surface taller than this (GPU texture limit).
CHROME_MAX_TEXTURE = 16384

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


# --------------------------------------------------------------------------- #
# Injected JavaScript
# --------------------------------------------------------------------------- #

JS_KILL_ANIMATIONS = r"""
(() => {
  if (document.getElementById('__wc_no_anim')) return;
  const style = document.createElement('style');
  style.id = '__wc_no_anim';
  style.textContent = `
    *, *::before, *::after {
      animation-delay: 0s !important;
      animation-duration: 0s !important;
      transition-delay: 0s !important;
      transition-duration: 0s !important;
    }
    html { scroll-behavior: auto !important; }
    /* smooth-scroll libraries fake the scroll position with a transform */
    [data-scroll-container], .smooth-scroll, #smooth-content {
      transform: none !important;
    }
  `;
  document.documentElement.appendChild(style);
})();
"""

JS_FORCE_LAZY = r"""
(() => {
  const pick = (el, keys) => {
    for (const k of keys) {
      const v = el.getAttribute(k);
      if (v && v.trim()) return v.trim();
    }
    return null;
  };

  document.querySelectorAll('img, iframe, video, source').forEach(el => {
    const src = pick(el, [
      'data-src','data-lazy-src','data-original','data-lazy',
      'data-url','data-echo'
    ]);
    if (src && (!el.getAttribute('src') ||
                el.getAttribute('src').startsWith('data:'))) {
      el.setAttribute('src', src);
    }
    const srcset = pick(el, [
      'data-srcset','data-lazy-srcset','data-sizes-srcset'
    ]);
    if (srcset && !el.getAttribute('srcset')) el.setAttribute('srcset', srcset);
    if (el.tagName === 'IMG') {
      el.setAttribute('loading', 'eager');
      el.setAttribute('decoding', 'sync');
      el.classList.add('lazyloaded', 'loaded', 'is-loaded');
      el.classList.remove('lazyload', 'lazy', 'unloaded');
    }
  });

  document.querySelectorAll(
    '[data-bg],[data-background],[data-background-image],[data-src-bg]'
  ).forEach(el => {
    const bg = pick(el, [
      'data-bg','data-background','data-background-image','data-src-bg'
    ]);
    if (bg && !el.style.backgroundImage) {
      el.style.backgroundImage = 'url("' + bg + '")';
    }
  });

  // <noscript><img ...></noscript> fallbacks used by lazy-load plugins
  document.querySelectorAll('noscript').forEach(ns => {
    if (ns.dataset.wcDone) return;
    if (/<img/i.test(ns.textContent || '')) {
      const holder = document.createElement('div');
      holder.innerHTML = ns.textContent;
      const img = holder.querySelector('img');
      const sibling = ns.previousElementSibling;
      if (img && sibling && sibling.tagName === 'IMG' &&
          !sibling.getAttribute('src')) {
        sibling.setAttribute('src', img.getAttribute('src') || '');
      }
    }
    ns.dataset.wcDone = '1';
  });
})();
"""

JS_REVEAL = r"""
(() => {
  const HINTS = ['aos','reveal','fade','anim','inview','in-view','appear','wow',
                 'scroll','slide','entrance','observe','js-','gsap','motion',
                 'parallax'];
  const ATTRS = ['data-aos','data-scroll','data-animate','data-animation',
                 'data-reveal','data-inview','data-observe','data-motion',
                 'data-delay'];
  let touched = 0;

  document.querySelectorAll('body *').forEach(el => {
    let cs;
    try { cs = getComputedStyle(el); } catch (e) { return; }
    if (!cs || cs.display === 'none') return;
    // leave genuinely hidden overlays (modals, cookie sheets, mobile menus) alone
    if (cs.position === 'fixed' && parseFloat(cs.opacity) === 0) return;

    const raw = el.className;
    const cls = (typeof raw === 'string'
                 ? raw
                 : (raw && raw.baseVal) || '').toLowerCase();
    const nameHint = HINTS.some(h => cls.includes(h));
    const attrHint = ATTRS.some(a => el.hasAttribute(a));
    const animHint = (cs.animationName && cs.animationName !== 'none') ||
                     /opacity|transform|all|clip|filter/.test(
                       cs.transitionProperty || '');

    const looksHidden = parseFloat(cs.opacity) < 0.99 ||
                        (cs.transform && cs.transform !== 'none' &&
                         cs.transform !== 'matrix(1, 0, 0, 1, 0, 0)') ||
                        cs.visibility === 'hidden' ||
                        (cs.clipPath && cs.clipPath !== 'none');

    if (looksHidden && (nameHint || attrHint || animHint)) {
      el.style.setProperty('opacity', '1', 'important');
      el.style.setProperty('visibility', 'visible', 'important');
      el.style.setProperty('transform', 'none', 'important');
      el.style.setProperty('filter', 'none', 'important');
      el.style.setProperty('clip-path', 'none', 'important');
      el.classList.add('aos-animate','is-visible','in-view','inview',
                       'visible','active','loaded','revealed','animated');
      touched++;
    }
  });
  return touched;
})();
"""

JS_DISMISS_CONSENT = r"""
(() => {
  const WORDS = /^(accept|accept all|allow all|agree|i agree|got it|ok|okay|continue|close|同意|接受|同意并继续)$/i;
  const SCOPE = /(cookie|consent|gdpr|privacy|banner|cmp|onetrust|didomi|cookiebot|klaro)/i;
  let clicked = 0;

  document.querySelectorAll(
    'button, a, [role="button"], input[type="button"], input[type="submit"]'
  ).forEach(b => {
    if (clicked >= 3) return;
    const label = (b.innerText || b.value ||
                   b.getAttribute('aria-label') || '').trim();
    if (!WORDS.test(label)) return;
    let ctx = '';
    let n = b;
    for (let i = 0; i < 6 && n; i++, n = n.parentElement) {
      ctx += ' ' + (n.id || '') + ' ' +
             (typeof n.className === 'string' ? n.className : '');
    }
    if (SCOPE.test(ctx) || SCOPE.test(label)) {
      try { b.click(); clicked++; } catch (e) {}
    }
  });

  // leftover fixed banners that block the top/bottom of the page
  document.querySelectorAll('div, section, aside').forEach(el => {
    const id = (el.id || '') + ' ' +
               (typeof el.className === 'string' ? el.className : '');
    if (!SCOPE.test(id)) return;
    const cs = getComputedStyle(el);
    if (cs.position === 'fixed' || cs.position === 'sticky') {
      el.style.setProperty('display', 'none', 'important');
    }
  });
  return clicked;
})();
"""

JS_IMAGES_READY = r"""
const imgs = Array.from(document.images);
if (!imgs.length) return true;
const done = imgs.filter(i => i.complete &&
                              (i.naturalWidth > 0 || i.currentSrc === ''));
return done.length / imgs.length >= 0.95;
"""

# Only needed by the scroll-and-stitch fallback: after the first tile we pin
# fixed/sticky headers so they don't repeat on every stitched slice.
JS_HIDE_FIXED = r"""
(() => {
  document.querySelectorAll('body *').forEach(el => {
    const cs = getComputedStyle(el);
    if (cs.position === 'fixed' || cs.position === 'sticky') {
      el.dataset.wcPos = el.style.position || '';
      el.style.setProperty('position', 'absolute', 'important');
    }
  });
})();
"""


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

def _extract_domain(url: str) -> str:
    """Extract the main domain name (without TLD) from a URL.

    Raises:
        ValueError: If no usable hostname can be derived from the URL.
    """
    parsed = urlparse(url)
    netloc = parsed.netloc or parsed.path
    if netloc.startswith("www."):
        netloc = netloc[4:]
    host = netloc.split(":")[0]
    domain = host.split(".")[0]
    if not domain or domain in ("localhost",) or domain.replace(".", "").isdigit():
        raise ValueError(
            f"Cannot derive a filename from URL '{url}': no valid domain. "
            "Pass an explicit 'filename' instead."
        )
    return domain


def _safe(driver: webdriver.Chrome, script: str, default=None):
    """Run JS, returning ``default`` if the browser rejects the script."""
    try:
        return driver.execute_script(script)
    except WebDriverException as exc:
        logger.debug("Injected script failed (ignored): %s", exc)
        return default


def _build_driver(
    headless: bool = True,
    width: int = 1920,
    height: int = 1080,
    scale: int = 1,
    user_agent: str = DEFAULT_USER_AGENT,
    page_load_timeout: int = 60,
) -> webdriver.Chrome:
    """Create a Chrome driver tuned for faithful rendering."""
    opts = Options()
    if headless:
        # the *new* headless mode renders like headful Chrome
        opts.add_argument("--headless=new")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--disable-gpu")
    opts.add_argument(f"--window-size={width},{height}")
    opts.add_argument("--hide-scrollbars")
    opts.add_argument("--force-color-profile=srgb")
    opts.add_argument("--font-render-hinting=none")
    opts.add_argument("--lang=en-US,en")
    opts.add_argument("--disable-blink-features=AutomationControlled")
    opts.add_argument(
        "--disable-features=IsolateOrigins,site-per-process,"
        "LazyImageLoading,LazyFrameLoading"
    )
    opts.add_argument(f"--force-device-scale-factor={scale}")
    opts.add_argument(f"--user-agent={user_agent}")
    opts.add_experimental_option("excludeSwitches", ["enable-automation"])
    opts.add_experimental_option("useAutomationExtension", False)
    opts.add_experimental_option("prefs", {
        "profile.default_content_setting_values.notifications": 2,
        "intl.accept_languages": "en-US,en",
    })

    driver = webdriver.Chrome(
        service=Service(ChromeDriverManager().install()), options=opts
    )
    try:
        driver.set_page_load_timeout(page_load_timeout)
        driver.set_window_size(width, height)
        try:
            driver.execute_cdp_cmd(
                "Page.addScriptToEvaluateOnNewDocument",
                {
                    "source": (
                        "Object.defineProperty(navigator,'webdriver',"
                        "{get:()=>undefined});"
                    )
                },
            )
        except WebDriverException as exc:
            # Anti-detection is best-effort; capture still works without it.
            logger.warning(
                "Could not install webdriver-stealth script: %s", exc
            )
    except Exception:
        # If post-construction setup fails, tear the driver down so it does
        # not leak, then re-raise.
        try:
            driver.quit()
        except WebDriverException:
            pass
        raise
    return driver


@contextmanager
def _managed_driver(**kwargs) -> Iterator[webdriver.Chrome]:
    """Context manager that guarantees the Chrome driver is quit."""
    driver = _build_driver(**kwargs)
    try:
        yield driver
    finally:
        try:
            driver.quit()
        except WebDriverException as exc:
            # Cleanup failure must not mask the real result/exception.
            logger.warning("Failed to quit Chrome cleanly: %s", exc)


def _wait_for_page_fully_loaded(
    driver: webdriver.Chrome, timeout: int = 30
) -> None:
    """readyState -> fonts -> images, each best-effort with its own budget."""
    try:
        WebDriverWait(driver, timeout).until(
            lambda d: d.execute_script("return document.readyState") == "complete"
        )
    except TimeoutException:
        logger.warning("Page did not reach readyState=complete within %ss; "
                       "continuing with partial render.", timeout)

    try:
        WebDriverWait(driver, 10).until(
            lambda d: d.execute_script(
                "return !document.fonts || document.fonts.status === 'loaded';"
            )
        )
    except TimeoutException:
        logger.warning("Web fonts did not finish loading; continuing.")

    try:
        WebDriverWait(driver, 15).until(lambda d: d.execute_script(JS_IMAGES_READY))
    except TimeoutException:
        logger.warning("Not all images finished loading; continuing.")


def _prime_page(
    driver: webdriver.Chrome,
    dismiss_consent: bool = True,
    step_pause: float = 0.45,
    max_scrolls: int = 80,
    settle: float = 1.2,
) -> None:
    """
    Walk the page top-to-bottom the way a visitor would so that lazy media loads
    and scroll-triggered sections reveal themselves, then force anything still
    mid-animation into its final state.
    """
    _safe(driver, JS_KILL_ANIMATIONS)
    if dismiss_consent:
        _safe(driver, JS_DISMISS_CONSENT, 0)
        time.sleep(0.6)

    viewport = _safe(driver, "return window.innerHeight;", 1080) or 1080
    step = max(200, int(viewport * 0.75))
    pos, scrolls = 0, 0

    while scrolls < max_scrolls:
        height = _safe(driver, """
            return Math.max(document.body.scrollHeight,
                            document.documentElement.scrollHeight,
                            document.body.offsetHeight,
                            document.documentElement.offsetHeight);
        """, 0) or 0

        if pos >= height - viewport:
            # settle once at the bottom in case more content streams in
            driver.execute_script("window.scrollTo(0, arguments[0]);", height)
            time.sleep(settle)
            _safe(driver, JS_FORCE_LAZY)
            new_height = _safe(
                driver,
                "return document.documentElement.scrollHeight;",
                height,
            ) or height
            if new_height <= height + 10:
                break
            height = new_height

        pos += step
        driver.execute_script("window.scrollTo(0, arguments[0]);", pos)
        time.sleep(step_pause)
        _safe(driver, JS_FORCE_LAZY)
        scrolls += 1

    driver.execute_script("window.scrollTo(0, 0);")
    time.sleep(0.5)

    _safe(driver, JS_FORCE_LAZY)
    _safe(driver, JS_REVEAL, 0)

    # give newly-requested images a chance to arrive and decode
    try:
        WebDriverWait(driver, 15).until(lambda d: d.execute_script(JS_IMAGES_READY))
    except TimeoutException:
        logger.warning("Images still loading after scroll-prime; continuing.")


def _page_metrics(driver: webdriver.Chrome) -> tuple[int, int]:
    """Full content width/height in CSS pixels."""
    try:
        m = driver.execute_cdp_cmd("Page.getLayoutMetrics", {})
        size = m.get("cssContentSize") or m.get("contentSize") or {}
        w, h = size.get("width"), size.get("height")
        if w and h:
            return int(math.ceil(w)), int(math.ceil(h))
    except WebDriverException as exc:
        logger.warning("CDP Page.getLayoutMetrics failed (%s); "
                       "falling back to JS scroll metrics.", exc)
    w = _safe(
        driver,
        "return Math.max(document.documentElement.scrollWidth, "
        "document.body.scrollWidth);",
        1920,
    )
    h = _safe(
        driver,
        "return Math.max(document.documentElement.scrollHeight, "
        "document.body.scrollHeight);",
        1080,
    )
    return int(w or 1920), int(h or 1080)


def _cdp_capture(
    driver: webdriver.Chrome, out_path: str, clip: Optional[dict] = None
) -> str:
    params = {"format": "png", "fromSurface": True, "captureBeyondViewport": True}
    if clip:
        params["clip"] = clip
    data = driver.execute_cdp_cmd("Page.captureScreenshot", params)["data"]
    with open(out_path, "wb") as fh:
        fh.write(base64.b64decode(data))
    return out_path


def _stitch_capture(
    driver: webdriver.Chrome,
    out_path: str,
    total_width: int,
    total_height: int,
) -> str:
    """Scroll-and-stitch for pages beyond Chrome's single-surface limit."""
    if not _HAS_PIL:
        raise RuntimeError(
            f"Page is {total_height}px tall (over Chrome's "
            f"{CHROME_MAX_TEXTURE}px limit) and Pillow is not installed for "
            "stitching. Run: pip install Pillow"
        )
    if total_width <= 0 or total_height <= 0:
        raise RuntimeError(
            f"Invalid page dimensions for stitching: "
            f"{total_width}x{total_height}."
        )

    viewport = _safe(driver, "return window.innerHeight;", 1080) or 1080
    if viewport <= 0:
        raise RuntimeError(
            f"Invalid viewport height ({viewport}) for stitching."
        )

    canvas = Image.new("RGB", (total_width, total_height), (255, 255, 255))
    offset, first = 0, True

    while offset < total_height:
        driver.execute_script("window.scrollTo(0, arguments[0]);", offset)
        time.sleep(0.35)
        if first:
            # after the first tile, pin headers/nav so they don't repeat
            _safe(driver, JS_HIDE_FIXED)
            first = False
        real_offset = _safe(
            driver, "return Math.round(window.pageYOffset);", offset
        ) or offset
        shot = Image.open(
            io.BytesIO(driver.get_screenshot_as_png())
        ).convert("RGB")
        if shot.width != total_width:
            shot = shot.resize(
                (total_width, int(shot.height * total_width / shot.width))
            )
        paste_y = min(real_offset, total_height - shot.height)
        if paste_y < 0:
            paste_y = 0
        canvas.paste(shot, (0, paste_y))
        next_offset = real_offset + viewport
        if next_offset <= offset:
            # no forward progress – avoid an infinite loop
            break
        offset = next_offset
        if real_offset + viewport >= total_height:
            break

    canvas.save(out_path, "PNG")
    return out_path


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #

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
    if not isinstance(url, str) or not url.strip():
        raise ValueError("'url' must be a non-empty string.")
    if not isinstance(output_dir, str) or not output_dir.strip():
        raise ValueError("'output_dir' must be a non-empty string.")
    if not isinstance(width, int) or width <= 0:
        raise ValueError("'width' must be a positive integer.")
    if not isinstance(height, int) or height <= 0:
        raise ValueError("'height' must be a positive integer.")
    if not isinstance(scale, (int, float)) or scale <= 0:
        raise ValueError("'scale' must be a positive number.")
    if not isinstance(max_scrolls, int) or max_scrolls < 1:
        raise ValueError("'max_scrolls' must be a positive integer.")

    url = url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"'{url}' is not a valid http(s) URL.")

    try:
        os.makedirs(output_dir, exist_ok=True)
    except OSError as exc:
        raise ValueError(
            f"Cannot create output directory '{output_dir}': {exc}"
        ) from exc

    if filename:
        out_name = filename
    else:
        domain = _extract_domain(url)
        out_name = f"{domain}_web_capture.png"
    out_path = os.path.abspath(os.path.join(output_dir, out_name))

    if os.path.exists(out_path) and not overwrite:
        raise ValueError(
            f"Output file already exists: '{out_path}'. "
            "Set overwrite=True to replace it."
        )

    def _report(pct: int) -> None:
        if progress_callback:
            progress_callback(max(0, min(100, int(pct))))

    _report(0)

    try:
        with _managed_driver(
            headless=headless, width=width, height=height, scale=int(scale)
        ) as driver:
            _report(10)

            try:
                driver.get(url)
            except TimeoutException:
                # page load timed out – work with whatever rendered
                logger.warning(
                    "Page load timed out for '%s'; capturing partial render.",
                    url,
                )
            except WebDriverException as exc:
                raise RuntimeError(
                    f"Failed to load '{url}': {exc}"
                ) from exc

            _report(30)
            _wait_for_page_fully_loaded(driver, timeout=30)

            _report(50)
            _prime_page(
                driver,
                dismiss_consent=dismiss_consent,
                settle=settle,
                max_scrolls=max_scrolls,
            )

            _report(70)

            if full_page:
                total_w, total_h = _page_metrics(driver)
                total_w = max(total_w, width)

                if total_h <= CHROME_MAX_TEXTURE:
                    try:
                        _cdp_capture(driver, out_path, clip={
                            "x": 0, "y": 0,
                            "width": total_w, "height": total_h, "scale": 1,
                        })
                    except WebDriverException as exc:
                        logger.warning(
                            "CDP full-page capture failed (%s); "
                            "falling back to scroll-and-stitch.", exc
                        )
                        _stitch_capture(driver, out_path, total_w, total_h)
                else:
                    _stitch_capture(driver, out_path, total_w, total_h)
            else:
                driver.execute_script("window.scrollTo(0, 0);")
                time.sleep(0.4)
                try:
                    _cdp_capture(driver, out_path, clip={
                        "x": 0, "y": 0,
                        "width": width, "height": height, "scale": 1,
                    })
                except WebDriverException as exc:
                    logger.warning(
                        "CDP viewport capture failed (%s); "
                        "falling back to save_screenshot.", exc
                    )
                    driver.save_screenshot(out_path)

            _report(90)

            if not os.path.exists(out_path) or os.path.getsize(out_path) < 1024:
                raise RuntimeError(
                    "Screenshot file is empty or suspiciously small."
                )

            _report(100)
            return out_path

    except (ValueError, RuntimeError):
        raise
    except Exception as exc:
        raise RuntimeError(f"Failed to capture screenshot: {exc}") from exc
