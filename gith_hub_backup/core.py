"""
env_config.py — Data-driven .env config dialog.

Reads env requirements from `env_requirements.json` in the configs folder.
Each entry defines: key, label, description, required, secret, placeholder, link.

Usage:
    from src.assets.env_config import ensure_env

    # Show dialog for requirements defined in env_requirements.json
    ensure_env()

    # Or pass subset by keys:
    ensure_env(keys=["GITHUB_TOKEN", "GITHUB_USER"])
"""

from __future__ import annotations

import json
import os
import platform
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

_IS_WINDOWS = platform.system() == "Windows"

# ── Data model ── #

@dataclass
class EnvRequirement:
    key: str
    label: str = ""
    description: str = ""
    required: bool = True
    secret: bool = True
    placeholder: str = ""
    link: str = ""

    def __post_init__(self):
        if not self.label:
            self.label = self.key.replace("_", " ").title()
        if not self.placeholder:
            self.placeholder = f"Enter {self.label.lower()}"


# ── Load requirements from JSON ── #

def _find_config_dir() -> Path:
    """Find the src/configs/ directory relative to this file or the app root."""
    # Three possible locations: frozen .app / workspace / relative to this module
    candidates = [
        Path(sys.executable).parent / "src" / "configs" if getattr(sys, "frozen", False) else None,
        Path(__file__).resolve().parent.parent / "configs",
        Path.cwd() / "src" / "configs",
    ]
    for p in candidates:
        if p and p.is_dir():
            return p
    # Fallback: create one
    fallback = Path(__file__).resolve().parent.parent / "configs"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def load_requirements(keys: list[str] | None = None) -> list[EnvRequirement]:
    """
    Load env requirements from env_requirements.json in the app's configs folder.

    If `keys` is provided, only return those entries (by key name).
    If `keys` is None, return ALL entries.
    """
    config_dir = _find_config_dir()
    req_file = config_dir / "env_requirements.json"

    if not req_file.is_file():
        return []

    try:
        data = json.loads(req_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []

    all_reqs = []
    for entry in data:
        req = EnvRequirement(
            key=entry.get("key", ""),
            label=entry.get("label", ""),
            description=entry.get("description", ""),
            required=entry.get("required", True),
            secret=entry.get("secret", True),
            placeholder=entry.get("placeholder", ""),
            link=entry.get("link", ""),
        )
        all_reqs.append(req)

    if keys:
        key_set = set(keys)
        return [r for r in all_reqs if r.key in key_set]
    return all_reqs


# ── Path / file helpers ── #

def get_base_path() -> Path:
    """Directory where .env should be saved (next to the exe/app)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent.parent  # app root


def _env_paths() -> list[Path]:
    paths = [get_base_path() / ".env"]
    if _IS_WINDOWS:
        up = os.environ.get("USERPROFILE", "")
        if up:
            paths.insert(0, Path(up) / ".env")
    return paths


def _load_env_dict() -> dict[str, str]:
    """Load .env values from any known location."""
    try:
        from dotenv import dotenv_values
    except ImportError:
        return {}
    for p in _env_paths():
        if p.is_file():
            vals = dotenv_values(str(p))
            if vals:
                return dict(vals)
    return {}


def _try_load_dotenv() -> None:
    """Load .env into os.environ if available."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    for p in _env_paths():
        if p.is_file():
            load_dotenv(str(p))
            return


def has_env(key: str) -> bool:
    """Quick check: is this env var set (env or .env file)?"""
    if os.environ.get(key, "").strip():
        return True
    return bool(_load_env_dict().get(key, "").strip())


def save_env_vars(values: dict[str, str]) -> str:
    """Write multiple env vars to .env next to the executable."""
    env_path = get_base_path() / ".env"

    existing = {}
    if env_path.is_file():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and "=" in line and not line.startswith("#"):
                k, _, v = line.partition("=")
                existing[k.strip()] = v.strip().strip('"').strip("'")

    existing.update(values)

    lines = [f'{k}="{v}"' for k, v in existing.items() if v]
    lines.append("")
    env_path.write_text("\n".join(lines), encoding="utf-8")

    for k, v in values.items():
        os.environ[k] = v

    return str(env_path)


# ── SVG eye icon ── #

_EYE_OPEN_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="18" height="18" '
    'fill="none" stroke="#aaa" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/>'
    '<circle cx="12" cy="12" r="3"/>'
    '</svg>'
)

_EYE_CLOSED_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="18" height="18" '
    'fill="none" stroke="#aaa" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">'
    '<path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94"/>'
    '<path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19"/>'
    '<line x1="1" y1="1" x2="23" y2="23"/>'
    '</svg>'
)


def show_env_dialog(
    parent_widget=None,
    requirements: list[EnvRequirement] | None = None,
    keys: list[str] | None = None,
    title: str = "Configuration Required",
    subtitle: str = "",
) -> bool:
    """
    Show the env configuration dialog modally.

    Args:
        parent_widget: Qt parent widget
        requirements: Explicit EnvRequirement list (takes priority)
        keys: If set, only show these env keys from env_requirements.json
        title: Dialog title
        subtitle: Dialog subtitle

    Returns: True if saved, False if cancelled
    """
    if requirements is None:
        requirements = load_requirements(keys)

    if not requirements:
        return True  # nothing needed

    from PyQt5.QtCore import Qt, QTimer
    from PyQt5.QtGui import QIcon, QPainter, QPixmap
    from PyQt5.QtSvg import QSvgRenderer
    from PyQt5.QtWidgets import (
        QAction, QApplication, QDialog, QHBoxLayout, QLabel,
        QLineEdit, QPushButton, QVBoxLayout,
    )

    existing = _load_env_dict()
    _try_load_dotenv()

    dlg = QDialog(parent_widget)
    dlg.setWindowTitle(title)
    dlg.setMinimumWidth(500)
    dlg.setStyleSheet("""
        QDialog {
            background-color: #1e1e1e;
            border: 2px solid #CDEBF0;
            border-radius: 12px;
        }
        QLabel {
            color: #CDEBF0;
            font-size: 13px;
            font-weight: bold;
            margin-top: 6px;
        }
        QLabel.field-desc {
            color: #888;
            font-size: 11px;
            font-weight: normal;
            margin-top: 0;
        }
        QLineEdit {
            background-color: #2a2a2a;
            color: white;
            border: 1px solid #444;
            border-radius: 6px;
            padding: 10px 36px 10px 10px;
            font-size: 14px;
            margin-bottom: 2px;
        }
        QLineEdit:focus {
            border: 1px solid #CDEBF0;
        }
        QPushButton {
            border-radius: 8px;
            padding: 10px 24px;
            font-size: 14px;
            font-weight: bold;
        }
        QLabel.link {
            color: #6af;
            font-size: 11px;
            font-weight: normal;
        }
    """)

    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(32, 28, 32, 28)
    lay.setSpacing(6)

    # Utility: render SVG to pixmap
    def _render_eye(svg: str, color: str = "#aaa") -> QPixmap:
        import xml.etree.ElementTree as ET
        root = ET.fromstring(svg)
        root.set("stroke", color)
        colored = ET.tostring(root, encoding="unicode")
        r = QSvgRenderer(QByteArray(colored.encode("utf-8")))
        pm = QPixmap(18, 18)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        r.render(p)
        p.end()
        return pm

    # Header
    header = QLabel(title, dlg)
    header.setStyleSheet("font-size: 18px; color: #CDEBF0; font-weight: bold; margin-bottom: 4px;")
    header.setAlignment(Qt.AlignCenter)
    lay.addWidget(header)

    if subtitle:
        sub = QLabel(subtitle, dlg)
        sub.setWordWrap(True)
        sub.setStyleSheet("font-size: 12px; color: #888; margin-bottom: 12px;")
        sub.setAlignment(Qt.AlignCenter)
        lay.addWidget(sub)

    # Create input fields
    input_widgets: dict[str, QLineEdit] = {}

    for req in requirements:
        lbl_text = req.label + ("  (required)" if req.required else "  (optional)")
        lbl = QLabel(lbl_text, dlg)
        lay.addWidget(lbl)

        if req.description:
            desc = QLabel(req.description, dlg)
            desc.setWordWrap(True)
            desc.setStyleSheet("font-size: 11px; color: #888; margin-top: 0; margin-bottom: 2px;")
            lay.addWidget(desc)

        inp = QLineEdit(dlg)
        inp.setPlaceholderText(req.placeholder)
        existing_val = existing.get(req.key, os.environ.get(req.key, ""))
        if existing_val:
            inp.setText(existing_val)
        input_widgets[req.key] = inp
        lay.addWidget(inp)

        # Eye toggle for secret fields
        if req.secret:
            inp.setEchoMode(QLineEdit.Password)

            from PyQt5.QtCore import QByteArray
            eye_pm = _render_eye(_EYE_OPEN_SVG, "#aaa")
            eye_act = QAction(QIcon(eye_pm), "", dlg)
            eye_act.setToolTip("Show value")

            def toggle(inp=inp, act=eye_act):
                if inp.echoMode() == QLineEdit.Password:
                    inp.setEchoMode(QLineEdit.Normal)
                    pm = _render_eye(_EYE_CLOSED_SVG, "#aaa")
                    act.setIcon(QIcon(pm))
                    act.setToolTip("Hide value")
                else:
                    inp.setEchoMode(QLineEdit.Password)
                    pm = _render_eye(_EYE_OPEN_SVG, "#aaa")
                    act.setIcon(QIcon(pm))
                    act.setToolTip("Show value")

            eye_act.triggered.connect(toggle)
            inp.addAction(eye_act, QLineEdit.TrailingPosition)
        else:
            inp.setEchoMode(QLineEdit.Normal)

        # Link to create credential
        if req.link:
            link = QLabel(f'<a href="{req.link}" style="color:#6af;">Create {req.label}</a>', dlg)
            link.setOpenExternalLinks(True)
            link.setStyleSheet("font-size: 11px; margin-bottom: 4px;")
            lay.addWidget(link)

    # Status
    status = QLabel("", dlg)
    status.setStyleSheet("font-size: 11px; color: #f55; margin-top: 4px;")
    status.setAlignment(Qt.AlignCenter)
    lay.addWidget(status)

    # Buttons
    btn_row = QHBoxLayout()
    btn_row.addStretch()

    cancel_btn = QPushButton("Cancel", dlg)
    cancel_btn.setStyleSheet(
        "QPushButton { background: #333; color: #CDEBF0; border: 1px solid #CDEBF0; }"
        "QPushButton:hover { background: #444; }"
    )
    cancel_btn.setCursor(Qt.PointingHandCursor)
    cancel_btn.clicked.connect(dlg.reject)
    btn_row.addWidget(cancel_btn)

    save_btn = QPushButton("Save & Continue", dlg)
    save_btn.setStyleSheet(
        "QPushButton { background: #CDEBF0; color: black; border: none; }"
        "QPushButton:hover { background: #BEE0E8; }"
    )
    save_btn.setCursor(Qt.PointingHandCursor)

    def on_save():
        values_to_save = {}
        missing = []
        for req in requirements:
            val = input_widgets[req.key].text().strip()
            if req.required and not val:
                missing.append(req.label)
            else:
                values_to_save[req.key] = val
        if missing:
            status.setText(f"Required: {', '.join(missing)}")
            return
        try:
            path = save_env_vars(values_to_save)
            status.setStyleSheet("font-size: 11px; color: #5f5; margin-top: 4px;")
            status.setText(f"Saved to: {path}")
            QTimer.singleShot(400, dlg.accept)
        except Exception as e:
            status.setText(f"Error: {e}")

    save_btn.clicked.connect(on_save)
    btn_row.addWidget(save_btn)
    btn_row.addStretch()
    lay.addLayout(btn_row)

    result = dlg.exec_()
    return result == QDialog.Accepted


def ensure_env(
    parent_widget=None,
    requirements: list[EnvRequirement] | None = None,
    keys: list[str] | None = None,
    title: str = "Configuration Required",
    subtitle: str = "",
) -> bool:
    """
    Check if required env vars are set. If not, show config dialog.

    Uses env_requirements.json from src/configs/ for field definitions.

    Args:
        parent_widget: Qt parent
        requirements: Explicit EnvRequirement list (takes priority)
        keys: If set, only show these keys from the JSON file
        title: Dialog title
        subtitle: Dialog subtitle

    Returns: True when configured, False if user cancelled
    """
    _try_load_dotenv()

    if requirements is None:
        requirements = load_requirements(keys)

    if not requirements:
        return True

    # Check if all required keys are already set
    all_present = all(
        has_env(req.key) for req in requirements if req.required
    )
    if all_present:
        return True

    return show_env_dialog(parent_widget, requirements, title=title, subtitle=subtitle)


# ── Backward-compat: predefined requirement sets (kept for tests) ── #

GITHUB_REQUIREMENTS = None  # Use load_requirements() instead
DMX_REQUIREMENT = None


# --------------------------------------------------------------------------- #
# Standalone test
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from PyQt5.QtWidgets import QApplication
    app = QApplication(sys.argv)
    if ensure_env(title="Test Config", subtitle="Testing the dialog"):
        print("Configured!")
    else:
        print("Cancelled")
    sys.exit(0)
