# App Requirement Generator

Scans your Python project's imports and automatically generates a requirements.txt file with resolved package versions.

## How it works

1. Select your Python project folder or entry script.
2. Click the "Scan" button to let the app analyze all import statements.
3. Wait for the app to resolve the matching pip packages and their versions.
4. Click "Generate" to export the requirements.txt file.
5. Review the generated file and save it to your project root.

## Tips

- Dynamic or conditional imports may be missed, so add them manually.
- Make sure your virtual environment is active before generating for accurate versions.
- Standard library modules are excluded; only third-party packages are included.

## Source

- App: AppRequirementGeneratorApp
- Module: AppRequirementGeneratorApp.py
- Support modules: engine.py

## Dependencies

- PySide6-Essentials>=6.6
- pyinstaller==6.14.2
- pyinstaller-hooks-contrib==2025.5

## Entry

def run(
    root: str,
    dry_run: bool = False,
    overwrite: bool = True,
    progress_callback: Optional[Callable[[int], None]] = None,
) -> str:
    """Scan a folder of Python apps and write pinned requirements.txt into each.

    Args:
        root: Root directory to scan for app folders (folders containing main.py).
        dry_run: If True, compute results but do not write any files.
        overwrite: If False, skip app folders that already contain requirements.txt.
        progress_callback: Optional callback receiving integer progress 0..100.

    Returns:
        A human-readable summary string with counts of scanned/written/skipped folders.

    Raises:
        ValueError: If root does not exist or is not a directory.
        RuntimeError: If importlib.metadata is unavailable.
    """
    root_path = Path(root).resolve()
    if not root_path.exists()