# Py App To EXE

Package a Python app into a Windows EXE and create a desktop shortcut.

## How it works

1. Select your main Python file (.py).
2. Click the "Package" button and wait for PyInstaller to finish building.
3. Confirm the generated EXE file in the output folder.
4. Click "Create Shortcut" to deploy the EXE to your desktop.

## Tips

- Make sure dependencies are installed before packaging, or the EXE may fail to run.
- The first build takes longer, so wait patiently for it to finish.
- The generated EXE only works on Windows.

## Source

- App: PyAppToEXEApp
- Module: PyAppToEXEApp.py

## Dependencies

- PySide6-Essentials>=6.6
- pyinstaller==6.14.2
- pyinstaller-hooks-contrib==2025.5

## Entry

def run(
    app_dir,
    output_dir,
    app_name=None,
    icon_path=None,
    create_shortcut=True,
    clean_build=True,
    timeout_sec=1800,
    progress_callback=None,
) -> str:
    """Package a Python app into a Windows EXE and deploy it.

    Delegates to the shared build_exe module so the factory's build logic and
    this app's build logic are identical (single source of truth).
    """
    from src.utils import build_exe
    from pathlib import Path

    def _report(pct, msg="")