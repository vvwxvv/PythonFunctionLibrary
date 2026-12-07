# Recover APP

Restore deleted files from the Windows Recycle Bin.

## How it works

1. Run RecoverAPP and wait for it to scan the Recycle Bin.
2. Select the files you want to restore in the list.
3. Click the "Restore" button and choose a save location.
4. Confirm the action and wait for recovery to finish.

## Tips

- Do not empty the Recycle Bin before recovery, or the files cannot be retrieved.
- Restore files to a different drive to avoid overwriting data in the original location.

## Source

- App: RecoverAPP
- Module: RecoverAPP.py

## Dependencies

- PySide6-Essentials>=6.6
- pyinstaller==6.14.2
- pyinstaller-hooks-contrib==2025.5

## Entry

def run(
    action: str,
    name_filter: Optional[str] = None,
    path_filter: Optional[str] = None,
    preview: bool = False,
    dry_run: bool = False,
    progress_callback: Optional[Callable[[int], None]] = None,
) -> str:
    """List or restore items from the Windows Recycle Bin via Shell COM.

    Args:
        action: Either "list" or "restore".
        name_filter: Optional case-insensitive substring match on item name.
        path_filter: Optional case-insensitive substring match on original path.
        preview: If True, never mutate; report what would be restored.
        dry_run: If True, restore is simulated without invoking the verb.
        progress_callback: Optional callback receiving 0..100 progress.

    Returns:
        A human-readable summary string (listing or restore report).

    Raises:
        ValueError: If action is invalid or restore is requested without filters.
        RuntimeError: If COM/pywin32 is unavailable or the Recycle Bin is inaccessible.
    """
    if action not in ("list", "restore")