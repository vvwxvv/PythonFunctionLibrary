"""jsx_gen.py — generate a customized PatternLock.jsx from a dot layout."""
import os

_TEMPLATE = os.path.join(os.path.dirname(__file__), "pattern_lock_template.jsx")


def generate_jsx(dots, size=800, min_points=6, shape_label="custom shape"):
    """Build a self-contained PatternLock.jsx with the custom dot layout.
    Coordinates are scaled into the 320x320 canvas space used by the app."""
    with open(_TEMPLATE, "r", encoding="utf-8") as fh:
        tpl = fh.read()
    scale = 320.0 / size
    rows = []
    for (x, y, pid) in dots:
        rows.append("  { x: %.1f, y: %.1f, id: %d }" % (x * scale, y * scale, pid))
    points_js = ",\n".join(rows)
    return (tpl
            .replace("__SHAPE_LABEL__", shape_label)
            .replace("__DOT_COUNT__", str(len(dots)))
            .replace("__MIN_POINTS__", str(min_points))
            .replace("__POINTS__", points_js))

