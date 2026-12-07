# Auto Namer

AutoNamerApp automatically generates and applies consistent names to your files in bulk.

## How it works

1. Select the files or folders you want to rename.
2. Set the naming rule, such as prefix, date, or sequence number.
3. Click Preview to check the generated new names.
4. Click Apply to finish the batch rename.

## Tips

- Back up important files before renaming.
- Preview helps you spot naming conflicts or mistakes.
- Sequence rules number files in their current order.

## Source

- App: AutoNamerApp
- Module: AutoNamerApp.py

## Dependencies

- PySide6-Essentials>=6.6
- pyinstaller==6.14.2
- pyinstaller-hooks-contrib==2025.5

## Entry

def run(root_dir: str, recursive: bool = True, skip_hidden: bool = True,
        pad: int = 2, start_index: int = 1,
        progress_callback: Optional[Callable[[int], None]] = None) -> int:
    """Rename every file under each folder in `root_dir` to
    "<folder.name>_<sequence>", preserving extensions.

    Args:
        root_dir: Root directory to scan. Must be an existing directory.
        recursive: If True, process every subfolder; otherwise only root.
        skip_hidden: If True, ignore dot-files and dot-directories.
        pad: Zero-padding width for the sequence number (>= 1).
        start_index: First sequence number to assign (>= 0).
        progress_callback: Optional callable receiving an int 0..100.

    Returns:
        Total number of files successfully renamed.

    Raises:
        ValueError: If `root_dir` is not a valid directory, if `pad`
            or `start_index` are out of range, or if `progress_callback`
            is provided but not callable.
        RuntimeError: If no files could be renamed while errors occurred
            in every processed folder.
    """
    if not isinstance(root_dir, str) or not root_dir.strip()