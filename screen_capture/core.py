#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Production‑ready screen capture utility.
Supports macOS (native screencapture) and Windows (PIL + tkinter).
Provides interactive area selection, full screen, and window capture.
"""

import os
import sys
import time
import platform
import subprocess
from pathlib import Path

# ---------- Windows 专用依赖 ----------
try:
    import tkinter as tk
    from PIL import ImageGrab
except ImportError:
    if platform.system() == "Windows":
        raise ImportError(
            "On Windows, please install Pillow and tkinter (usually bundled with Python). "
            "Run: pip install Pillow"
        )


class ScreenCaptureError(Exception):
    """Custom exception for screen capture failures."""
    pass


class ScreenCapture:
    """
    Cross‑platform screen capture engine.
    """

    def __init__(self, verbose: bool = True):
        self.verbose = verbose
        self.os_name = platform.system()
        self._check_platform()

    def _check_platform(self):
        if self.os_name not in ("Darwin", "Windows"):
            raise NotImplementedError(
                f"Platform '{self.os_name}' is not supported. Only macOS and Windows are supported."
            )
        if self.verbose:
            print(f"[INFO] Running on {self.os_name}")

    # ---------- Public Methods ----------
    def capture_area(self, output_path: str, timeout: int = 120) -> bool:
        output_path = os.path.expanduser(output_path)
        self._ensure_dir(output_path)
        if self.os_name == "Darwin":
            return self._capture_area_macos(output_path, timeout)
        elif self.os_name == "Windows":
            return self._capture_area_windows(output_path)
        else:
            raise ScreenCaptureError("Unsupported OS")

    def capture_full(self, output_path: str, timeout: int = 60) -> bool:
        output_path = os.path.expanduser(output_path)
        self._ensure_dir(output_path)
        if self.os_name == "Darwin":
            return self._capture_full_macos(output_path, timeout)
        elif self.os_name == "Windows":
            return self._capture_full_windows(output_path)
        else:
            raise ScreenCaptureError("Unsupported OS")

    def capture_window(self, output_path: str, timeout: int = 60) -> bool:
        output_path = os.path.expanduser(output_path)
        self._ensure_dir(output_path)
        if self.os_name == "Darwin":
            return self._capture_window_macos(output_path, timeout)
        elif self.os_name == "Windows":
            if self.verbose:
                print("[WARN] Window capture not natively supported on Windows. Falling back to full screen.")
            return self.capture_full(output_path, timeout)
        else:
            raise ScreenCaptureError("Unsupported OS")

    # ---------- macOS Implementations ----------
    def _capture_area_macos(self, output_path: str, timeout: int) -> bool:
        cmd = ["screencapture", "-i", "-r", output_path]
        try:
            subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)
        except subprocess.TimeoutExpired:
            raise ScreenCaptureError(f"macOS screencapture timed out after {timeout}s")
        if os.path.isfile(output_path) and os.path.getsize(output_path) > 0:
            if self.verbose:
                print(f"[OK] Captured area to {output_path}")
            return True
        # Fallback
        cmd2 = ["screencapture", "-is", "-r", output_path]
        try:
            subprocess.run(cmd2, capture_output=True, timeout=timeout, check=False)
        except subprocess.TimeoutExpired:
            raise ScreenCaptureError(f"macOS screencapture (fallback) timed out after {timeout}s")
        if os.path.isfile(output_path) and os.path.getsize(output_path) > 0:
            if self.verbose:
                print(f"[OK] Captured area (fallback) to {output_path}")
            return True
        if self.verbose:
            print("[INFO] User cancelled or no area selected.")
        return False

    def _capture_full_macos(self, output_path: str, timeout: int) -> bool:
        cmd = ["screencapture", "-x", "-r", output_path]
        try:
            subprocess.run(cmd, capture_output=True, timeout=timeout, check=True)
        except subprocess.CalledProcessError as e:
            raise ScreenCaptureError(f"macOS screencapture failed: {e.stderr.decode()}")
        except subprocess.TimeoutExpired:
            raise ScreenCaptureError(f"macOS screencapture timed out after {timeout}s")
        if os.path.isfile(output_path) and os.path.getsize(output_path) > 0:
            if self.verbose:
                print(f"[OK] Captured full screen to {output_path}")
            return True
        return False

    def _capture_window_macos(self, output_path: str, timeout: int) -> bool:
        cmd = ["screencapture", "-w", "-r", output_path]
        try:
            subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)
        except subprocess.TimeoutExpired:
            raise ScreenCaptureError(f"macOS screencapture timed out after {timeout}s")
        if os.path.isfile(output_path) and os.path.getsize(output_path) > 0:
            if self.verbose:
                print(f"[OK] Captured window to {output_path}")
            return True
        if self.verbose:
            print("[INFO] User cancelled window selection.")
        return False

    # ---------- Windows Implementations ----------
    def _capture_area_windows(self, output_path: str) -> bool:
        """
        Enhanced Windows area selection with clear crosshair cursor
        and highly visible selection rectangle.
        """
        root = tk.Tk()
        root.attributes("-fullscreen", True)
        root.attributes("-topmost", True)
        root.attributes("-alpha", 0.3)          # semi‑transparent overlay
        root.configure(background="black")

        # ---- Force crosshair cursor immediately ----
        root.config(cursor="cross")
        root.update()  # ensure the cursor style is applied

        # Variables
        start_x = start_y = None
        rect_id = None
        selection_made = False
        bbox = None

        canvas = tk.Canvas(root, highlightthickness=0, bg="black", cursor="cross")
        canvas.pack(fill=tk.BOTH, expand=True)

        def on_mouse_down(event):
            nonlocal start_x, start_y, rect_id
            start_x, start_y = event.x, event.y
            if rect_id:
                canvas.delete(rect_id)
            # Create a very visible rectangle: bright white border + light blue semi‑transparent fill
            rect_id = canvas.create_rectangle(
                start_x, start_y, start_x, start_y,
                outline="#FFFFFF",        # pure white border
                width=4,                  # thicker border
                fill="#88CCFF",           # light blue fill
                stipple="gray25",         # semi‑transparent pattern
                dash=(8, 4)               # longer dash for clarity
            )

        def on_mouse_move(event):
            nonlocal rect_id
            if start_x is not None and start_y is not None and rect_id:
                canvas.coords(rect_id, start_x, start_y, event.x, event.y)

        def on_mouse_up(event):
            nonlocal start_x, start_y, bbox, selection_made
            if start_x is not None and start_y is not None:
                x1, y1 = min(start_x, event.x), min(start_y, event.y)
                x2, y2 = max(start_x, event.x), max(start_y, event.y)
                if (x2 - x1) > 5 and (y2 - y1) > 5:
                    bbox = (x1, y1, x2, y2)
                    selection_made = True
                else:
                    if self.verbose:
                        print("[INFO] Selection too small, ignored.")
                start_x = start_y = None
            root.quit()

        canvas.bind("<ButtonPress-1>", on_mouse_down)
        canvas.bind("<B1-Motion>", on_mouse_move)
        canvas.bind("<ButtonRelease-1>", on_mouse_up)
        root.bind("<Escape>", lambda e: root.quit())

        root.mainloop()
        root.destroy()

        if not selection_made or bbox is None:
            if self.verbose:
                print("[INFO] No area selected.")
            return False

        try:
            img = ImageGrab.grab(bbox=bbox, include_layered_windows=False)
            img.save(output_path, "PNG")
            if self.verbose:
                print(f"[OK] Captured area to {output_path}")
            return True
        except Exception as e:
            raise ScreenCaptureError(f"Failed to capture selected area: {e}")

    def _capture_full_windows(self, output_path: str) -> bool:
        try:
            img = ImageGrab.grab(include_layered_windows=False)
            img.save(output_path, "PNG")
            if self.verbose:
                print(f"[OK] Captured full screen to {output_path}")
            return True
        except Exception as e:
            raise ScreenCaptureError(f"Failed to capture full screen: {e}")

    # ---------- Helpers ----------
    def _ensure_dir(self, file_path: str):
        parent = os.path.dirname(file_path)
        if parent and not os.path.exists(parent):
            os.makedirs(parent, exist_ok=True)

    @staticmethod
    def generate_filename(folder: str, prefix: str = "capture") -> str:
        folder = os.path.expanduser(folder)
        ts = time.strftime("%Y%m%d_%H%M%S")
        return os.path.join(folder, f"{prefix}_{ts}.png")

    @staticmethod
    def get_desktop_path() -> str:
        return str(Path.home() / "Desktop")


# ---------- Command‑line entry ----------
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Cross‑platform screen capture")
    parser.add_argument("-o", "--output", help="Output file path")
    parser.add_argument("-m", "--mode", choices=["area", "full", "window"], default="area")
    parser.add_argument("-p", "--prefix", default="screenshot")
    args = parser.parse_args()

    cap = ScreenCapture(verbose=True)
    if args.output:
        out = os.path.expanduser(args.output)
        if os.path.isdir(out):
            out = cap.generate_filename(out, args.prefix)
    else:
        out = cap.generate_filename(cap.get_desktop_path(), args.prefix)

    if args.mode == "area":
        success = cap.capture_area(out)
    elif args.mode == "full":
        success = cap.capture_full(out)
    elif args.mode == "window":
        success = cap.capture_window(out)
    else:
        success = False
    sys.exit(0 if success else 1)