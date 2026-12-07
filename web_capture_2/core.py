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
"""

from __future__ import annotations

import base64
import io
import math
import os
import time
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
except ImportError:  # stitching fallback unavailable, everything else still works
    _HAS_PIL = False


# Chrome cannot allocate a single surface taller than this (GPU texture limit).
CHROME_MAX_TEXTURE = 16384

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


class WebCaptureError(Exception):
    """Custom exception for capture failures."""
    pass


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
    const src = pick(el, ['data-src','data-lazy-src','data-original','data-lazy','data-url','data-echo']);
    if (src && (!el.getAttribute('src') || el.getAttribute('src').startsWith('data:'))) {
      el.setAttribute('src', src);
    }
    const srcset = pick(el, ['data-srcset','data-lazy-srcset','data-sizes-srcset']);
    if (srcset && !el.getAttribute('srcset')) el.setAttribute('srcset', srcset);
    if (el.tagName === 'IMG') {
      el.setAttribute('loading', 'eager');
      el.setAttribute('decoding', 'sync');
      el.classList.add('lazyloaded', 'loaded', 'is-loaded');
      el.classList.remove('lazyload', 'lazy', 'unloaded');
    }
  });

  document.querySelectorAll('[data-bg],[data-background],[data-background-image],[data-src-bg]').forEach(el => {
    const bg = pick(el, ['data-bg','data-background','data-background-image','data-src-bg']);
    if (bg && !el.style.backgroundImage) el.style.backgroundImage = 'url("' + bg + '")';
  });

  // <noscript><img ...></noscript> fallbacks used by lazy-load plugins
  document.querySelectorAll('noscript').forEach(ns => {
    if (ns.dataset.wcDone) return;
    if (/<img/i.test(ns.textContent || '')) {
      const holder = document.createElement('div');
      holder.innerHTML = ns.textContent;
      const img = holder.querySelector('img');
      const sibling = ns.previousElementSibling;
      if (img && sibling && sibling.tagName === 'IMG' && !sibling.getAttribute('src')) {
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
                 'scroll','slide','entrance','observe','js-','gsap','motion','parallax'];
  const ATTRS = ['data-aos','data-scroll','data-animate','data-animation','data-reveal',
                 'data-inview','data-observe','data-motion','data-delay'];
  let touched = 0;

  document.querySelectorAll('body *').forEach(el => {
    let cs;
    try { cs = getComputedStyle(el); } catch (e) { return; }
    if (!cs || cs.display === 'none') return;
    // leave genuinely hidden overlays (modals, cookie sheets, mobile menus) alone
    if (cs.position === 'fixed' && parseFloat(cs.opacity) === 0) return;

    const raw = el.className;
    const cls = (typeof raw === 'string' ? raw : (raw && raw.baseVal) || '').toLowerCase();
    const nameHint = HINTS.some(h => cls.includes(h));
    const attrHint = ATTRS.some(a => el.hasAttribute(a));
    const animHint = (cs.animationName && cs.animationName !== 'none') ||
                     /opacity|transform|all|clip|filter/.test(cs.transitionProperty || '');

    const looksHidden = parseFloat(cs.opacity) < 0.99 ||
                        (cs.transform && cs.transform !== 'none' && cs.transform !== 'matrix(1, 0, 0, 1, 0, 0)') ||
                        cs.visibility === 'hidden' ||
                        (cs.clipPath && cs.clipPath !== 'none');

    if (looksHidden && (nameHint || attrHint || animHint)) {
      el.style.setProperty('opacity', '1', 'important');
      el.style.setProperty('visibility', 'visible', 'important');
      el.style.setProperty('transform', 'none', 'important');
      el.style.setProperty('filter', 'none', 'important');
      el.style.setProperty('clip-path', 'none', 'important');
      el.classList.add('aos-animate','is-visible','in-view','inview','visible','active','loaded','revealed','animated');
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

  document.querySelectorAll('button, a, [role="button"], input[type="button"], input[type="submit"]').forEach(b => {
    if (clicked >= 3) return;
    const label = (b.innerText || b.value || b.getAttribute('aria-label') || '').trim();
    if (!WORDS.test(label)) return;
    let ctx = '';
    let n = b;
    for (let i = 0; i < 6 && n; i++, n = n.parentElement) {
      ctx += ' ' + (n.id || '') + ' ' + (typeof n.className === 'string' ? n.className : '');
    }
    if (SCOPE.test(ctx) || SCOPE.test(label)) { try { b.click(); clicked++; } catch (e) {} }
  });

  // leftover fixed banners that block the top/bottom of the page
  document.querySelectorAll('div, section, aside').forEach(el => {
    const id = (el.id || '') + ' ' + (typeof el.className === 'string' ? el.className : '');
    if (!SCOPE.test(id)) return;
    const cs = getComputedStyle(el);
    if (cs.position === 'fixed' || cs.position === 'sticky') el.style.setProperty('display', 'none', 'important');
  });
  return clicked;
})();
"""

JS_IMAGES_READY = r"""
const imgs = Array.from(document.images);
if (!imgs.length) return true;
const done = imgs.filter(i => i.complete && (i.naturalWidth > 0 || i.currentSrc === ''));
return done.length / imgs.length >= 0.95;
"""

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

def extract_domain(url):
    """Extract the main domain name (without TLD) from a URL."""
    parsed = urlparse(url)
    netloc = parsed.netloc or parsed.path
    if netloc.startswith('www.'):
        netloc = netloc[4:]
    domain = netloc.split('.')[0]
    return domain or "capture"


def _log(logger, msg):
    if logger:
        logger.info(msg)
    else:
        print(msg)


def _safe(driver, script, default=None):
    try:
        return driver.execute_script(script)
    except WebDriverException:
        return default


def build_driver(headless=True, width=1920, height=1080, scale=1,
                 user_agent=DEFAULT_USER_AGENT, page_load_timeout=60):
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
    opts.add_argument("--disable-features=IsolateOrigins,site-per-process,LazyImageLoading,LazyFrameLoading")
    opts.add_argument(f"--force-device-scale-factor={scale}")
    opts.add_argument(f"--user-agent={user_agent}")
    opts.add_experimental_option("excludeSwitches", ["enable-automation"])
    opts.add_experimental_option("useAutomationExtension", False)
    opts.add_experimental_option("prefs", {
        "profile.default_content_setting_values.notifications": 2,
        "intl.accept_languages": "en-US,en",
    })

    driver = webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=opts)
    driver.set_page_load_timeout(page_load_timeout)
    driver.set_window_size(width, height)

    try:
        driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
            "source": "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});"
        })
    except WebDriverException:
        pass
    return driver


def wait_for_page_fully_loaded(driver, timeout=30, logger=None):
    """readyState -> fonts -> images, each best-effort with its own budget."""
    try:
        WebDriverWait(driver, timeout).until(
            lambda d: d.execute_script("return document.readyState") == "complete"
        )
    except TimeoutException:
        _log(logger, "readyState never reached 'complete' – continuing.")

    try:
        WebDriverWait(driver, 10).until(
            lambda d: d.execute_script(
                "return !document.fonts || document.fonts.status === 'loaded';"
            )
        )
    except TimeoutException:
        pass

    try:
        WebDriverWait(driver, 15).until(lambda d: d.execute_script(JS_IMAGES_READY))
    except TimeoutException:
        pass


def prime_page(driver, dismiss_consent=True, step_pause=0.45, max_scrolls=80,
               settle=1.2, logger=None):
    """
    Walk the page top-to-bottom the way a visitor would so that lazy media loads
    and scroll-triggered sections reveal themselves, then force anything still
    mid-animation into its final state.
    """
    _safe(driver, JS_KILL_ANIMATIONS)
    if dismiss_consent:
        clicked = _safe(driver, JS_DISMISS_CONSENT, 0)
        if clicked:
            _log(logger, f"Dismissed {clicked} consent/cookie element(s).")
            time.sleep(0.6)

    viewport = _safe(driver, "return window.innerHeight;", 1080) or 1080
    step = max(200, int(viewport * 0.75))
    pos, scrolls = 0, 0

    while scrolls < max_scrolls:
        height = _safe(driver, """
            return Math.max(document.body.scrollHeight, document.documentElement.scrollHeight,
                            document.body.offsetHeight, document.documentElement.offsetHeight);
        """, 0) or 0

        if pos >= height - viewport:
            # settle once at the bottom in case more content streams in
            driver.execute_script("window.scrollTo(0, arguments[0]);", height)
            time.sleep(settle)
            _safe(driver, JS_FORCE_LAZY)
            new_height = _safe(driver, "return document.documentElement.scrollHeight;", height) or height
            if new_height <= height + 10:
                break
            height = new_height

        pos += step
        driver.execute_script("window.scrollTo(0, arguments[0]);", pos)
        time.sleep(step_pause)
        _safe(driver, JS_FORCE_LAZY)
        scrolls += 1

    if scrolls >= max_scrolls:
        _log(logger, "Hit scroll cap (infinite-scroll page?) – capturing what loaded.")

    driver.execute_script("window.scrollTo(0, 0);")
    time.sleep(0.5)

    _safe(driver, JS_FORCE_LAZY)
    revealed = _safe(driver, JS_REVEAL, 0)
    _log(logger, f"Forced {revealed} hidden/animating element(s) to visible state.")

    # give newly-requested images a chance to arrive and decode
    try:
        WebDriverWait(driver, 15).until(lambda d: d.execute_script(JS_IMAGES_READY))
    except TimeoutException:
        _log(logger, "Some images never finished loading – capturing anyway.")
    time.sleep(settle)


def _page_metrics(driver):
    """Full content width/height in CSS pixels."""
    try:
        m = driver.execute_cdp_cmd("Page.getLayoutMetrics", {})
        size = m.get("cssContentSize") or m.get("contentSize") or {}
        w, h = size.get("width"), size.get("height")
        if w and h:
            return int(math.ceil(w)), int(math.ceil(h))
    except WebDriverException:
        pass
    w = _safe(driver, "return Math.max(document.documentElement.scrollWidth, document.body.scrollWidth);", 1920)
    h = _safe(driver, "return Math.max(document.documentElement.scrollHeight, document.body.scrollHeight);", 1080)
    return int(w or 1920), int(h or 1080)


def _cdp_capture(driver, out_path, clip=None):
    params = {"format": "png", "fromSurface": True, "captureBeyondViewport": True}
    if clip:
        params["clip"] = clip
    data = driver.execute_cdp_cmd("Page.captureScreenshot", params)["data"]
    with open(out_path, "wb") as fh:
        fh.write(base64.b64decode(data))
    return out_path


def _stitch_capture(driver, out_path, total_width, total_height, logger=None):
    """Scroll-and-stitch for pages beyond Chrome's single-surface limit."""
    if not _HAS_PIL:
        raise WebCaptureError(
            f"Page is {total_height}px tall (over Chrome's {CHROME_MAX_TEXTURE}px limit) "
            "and Pillow is not installed for stitching. Run: pip install Pillow"
        )

    viewport = _safe(driver, "return window.innerHeight;", 1080) or 1080
    canvas = Image.new("RGB", (total_width, total_height), (255, 255, 255))
    offset, first = 0, True

    while offset < total_height:
        driver.execute_script("window.scrollTo(0, arguments[0]);", offset)
        time.sleep(0.35)
        if first:
            # after the first tile, pin headers/nav so they don't repeat
            _safe(driver, JS_HIDE_FIXED)
            first = False
        real_offset = _safe(driver, "return Math.round(window.pageYOffset);", offset) or offset
        shot = Image.open(io.BytesIO(driver.get_screenshot_as_png())).convert("RGB")
        if shot.width != total_width:
            shot = shot.resize((total_width, int(shot.height * total_width / shot.width)))
        canvas.paste(shot, (0, min(real_offset, total_height - shot.height)))
        offset = real_offset + viewport
        if real_offset + viewport >= total_height:
            break

    canvas.save(out_path, "PNG")
    _log(logger, f"Stitched {total_height}px page from viewport tiles.")
    return out_path


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #

def take_screenshot(url, output_dir, full_page=False, headless=True, logger=None,
                    width=1920, height=1080, scale=1, dismiss_consent=True,
                    settle=1.2, max_scrolls=80, filename=None, driver=None):
    """
    Capture a screenshot of `url` as it would look to a real visitor.

    Saves {domain}_web_capture.png in output_dir and returns the full path.
    Pass an existing `driver` to reuse one browser across a batch of URLs.
    """
    os.makedirs(output_dir, exist_ok=True)
    domain = extract_domain(url)
    out_path = os.path.join(output_dir, filename or f"{domain}_web_capture.png")

    owns_driver = driver is None
    if owns_driver:
        driver = build_driver(headless=headless, width=width, height=height, scale=scale)

    try:
        _log(logger, f"Loading {url} ...")
        try:
            driver.get(url)
        except TimeoutException:
            _log(logger, "Page load timed out – working with what rendered so far.")

        wait_for_page_fully_loaded(driver, timeout=30, logger=logger)
        prime_page(driver, dismiss_consent=dismiss_consent, settle=settle,
                   max_scrolls=max_scrolls, logger=logger)

        if full_page:
            total_w, total_h = _page_metrics(driver)
            total_w = max(total_w, width)
            _log(logger, f"Full-page capture: {total_w}x{total_h}px")

            if total_h <= CHROME_MAX_TEXTURE:
                try:
                    _cdp_capture(driver, out_path, clip={
                        "x": 0, "y": 0, "width": total_w, "height": total_h, "scale": 1,
                    })
                except WebDriverException as exc:
                    _log(logger, f"CDP capture failed ({exc}) – stitching instead.")
                    _stitch_capture(driver, out_path, total_w, total_h, logger=logger)
            else:
                _log(logger, f"Page exceeds {CHROME_MAX_TEXTURE}px – stitching.")
                _stitch_capture(driver, out_path, total_w, total_h, logger=logger)
        else:
            driver.execute_script("window.scrollTo(0, 0);")
            time.sleep(0.4)
            _log(logger, "Capturing visible viewport...")
            try:
                _cdp_capture(driver, out_path, clip={
                    "x": 0, "y": 0, "width": width, "height": height, "scale": 1,
                })
            except WebDriverException:
                driver.save_screenshot(out_path)

        if not os.path.exists(out_path) or os.path.getsize(out_path) < 1024:
            raise WebCaptureError("Screenshot file is empty or suspiciously small.")

        _log(logger, f"Screenshot saved to {out_path}")
        return out_path

    except WebCaptureError:
        raise
    except Exception as exc:
        raise WebCaptureError(f"Failed to capture screenshot: {exc}")
    finally:
        if owns_driver:
            driver.quit()


def take_screenshots(urls, output_dir, **kwargs):
    """
    Batch helper – reuses one browser for the whole list.
    Returns {url: path_or_None}; failures are logged, not fatal.
    """
    logger = kwargs.get("logger")
    driver = build_driver(
        headless=kwargs.get("headless", True),
        width=kwargs.get("width", 1920),
        height=kwargs.get("height", 1080),
        scale=kwargs.get("scale", 1),
    )
    results = {}
    try:
        for url in urls:
            try:
                results[url] = take_screenshot(url, output_dir, driver=driver, **kwargs)
            except WebCaptureError as exc:
                _log(logger, f"[skip] {url}: {exc}")
                results[url] = None
    finally:
        driver.quit()
    return results