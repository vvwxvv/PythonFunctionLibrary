import os
import sys
import json
from typing import Optional, Callable, List, Dict, Any

try:
    import pythoncom
    import win32com.client
    _HAS_COM = True
except ImportError:
    _HAS_COM = False

_RECYCLE_BIN_NAMESPACE = 0xA
_DETAIL_SCAN_LIMIT = 40


def _find_detail_index(bin_ns: Any, label: str) -> int:
    """Scan GetDetailsOf(None, i) to find the column index for a label."""
    target = label.lower()
    for i in range(_DETAIL_SCAN_LIMIT):
        try:
            header = bin_ns.GetDetailsOf(None, i)
        except Exception:
            continue
        if header and str(header).strip().lower() == target:
            return i
    return -1


def _enumerate_items(bin_ns: Any) -> List[Dict[str, Any]]:
    """Build a list of item dicts from the Recycle Bin namespace."""
    items = bin_ns.Items()
    if items is None:
        return []

    orig_idx = _find_detail_index(bin_ns, "Original Location")
    date_idx = _find_detail_index(bin_ns, "Date Deleted")

    result: List[Dict[str, Any]] = []
    for item in items:
        try:
            recycle_path = str(item.Path)
        except Exception:
            recycle_path = ""
        try:
            name = str(item.Name)
        except Exception:
            name = ""
        try:
            is_folder = bool(item.IsFolder)
        except Exception:
            is_folder = False
        try:
            size = int(item.Size)
        except Exception:
            size = 0

        original_path = ""
        if orig_idx >= 0:
            try:
                original_path = str(bin_ns.GetDetailsOf(item, orig_idx) or "")
            except Exception:
                original_path = ""

        deleted_date = ""
        if date_idx >= 0:
            try:
                deleted_date = str(bin_ns.GetDetailsOf(item, date_idx) or "")
            except Exception:
                deleted_date = ""

        result.append({
            "name": name,
            "original_path": original_path,
            "recycle_path": recycle_path,
            "size": size,
            "deleted_date": deleted_date,
            "is_folder": is_folder,
        })
    return result


def _matches(item: Dict[str, Any], name_filter: Optional[str],
             path_filter: Optional[str]) -> bool:
    """Return True if item passes the given filters."""
    if name_filter:
        if name_filter.lower() not in item["name"].lower():
            return False
    if path_filter:
        if path_filter.lower() not in item["original_path"].lower():
            return False
    return True


def _format_listing(items: List[Dict[str, Any]]) -> str:
    """Format item dicts as a readable listing."""
    if not items:
        return "No recoverable items found."
    lines = [f"Recoverable items: {len(items)}", ""]
    for i, it in enumerate(items, 1):
        kind = "DIR " if it["is_folder"] else "FILE"
        lines.append(f"{i}. [{kind}] {it['name']}")
        lines.append(f"    Original: {it['original_path'] or '(unknown)'}")
        lines.append(f"    Deleted:  {it['deleted_date'] or '(unknown)'}")
        lines.append(f"    Size:     {it['size']} bytes")
        lines.append(f"    Recycle:  {it['recycle_path']}")
    return "\n".join(lines)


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
    if action not in ("list", "restore"):
        raise ValueError(f"Invalid action '{action}'; expected 'list' or 'restore'.")
    if action == "restore" and not name_filter and not path_filter:
        raise ValueError(
            "Refusing to restore all items blindly; provide name_filter or path_filter."
        )
    if not _HAS_COM:
        raise RuntimeError(
            "pywin32 (pythoncom/win32com) is required but not installed."
        )

    if progress_callback:
        progress_callback(5)

    pythoncom.CoInitialize()
    try:
        try:
            shell = win32com.client.Dispatch("Shell.Application")
        except Exception as exc:
            raise RuntimeError(f"Failed to create Shell.Application: {exc}") from exc

        try:
            bin_ns = shell.Namespace(_RECYCLE_BIN_NAMESPACE)
        except Exception as exc:
            raise RuntimeError(f"Failed to open Recycle Bin namespace: {exc}") from exc
        if bin_ns is None:
            raise RuntimeError("Recycle Bin namespace unavailable (0xA).")

        if progress_callback:
            progress_callback(20)

        all_items = _enumerate_items(bin_ns)

        if progress_callback:
            progress_callback(50)

        selected = [it for it in all_items if _matches(it, name_filter, path_filter)]

        if action == "list":
            if progress_callback:
                progress_callback(100)
            return _format_listing(selected)

        # action == "restore"
        if not selected:
            if progress_callback:
                progress_callback(100)
            return "No matching items to restore."

        if preview or dry_run:
            lines = [
                f"Preview: {len(selected)} item(s) would be restored:",
                "",
            ]
            for i, it in enumerate(selected, 1):
                lines.append(
                    f"{i}. {it['name']} -> {it['original_path'] or '(unknown)'}"
                )
            if progress_callback:
                progress_callback(100)
            return "\n".join(lines)

        # Perform actual restore via InvokeVerb on each matching FolderItem.
        items_com = bin_ns.Items()
        selected_paths = {it["recycle_path"] for it in selected}
        restored = 0
        failed: List[str] = []
        total = len(selected)
        processed = 0

        for item in items_com:
            try:
                item_path = str(item.Path)
            except Exception:
                continue
            if item_path not in selected_paths:
                continue
            try:
                item.InvokeVerb("restore")
                restored += 1
            except Exception as exc:
                failed.append(f"{item_path}: {exc}")
            processed += 1
            if progress_callback:
                pct = 50 + int(50 * processed / max(total, 1))
                progress_callback(min(pct, 100))

        if progress_callback:
            progress_callback(100)

        lines = [f"Restore complete: {restored}/{total} succeeded."]
        if failed:
            lines.append("Failures:")
            lines.extend(f"  - {f}" for f in failed)
        return "\n".join(lines)
    finally:
        pythoncom.CoUninitialize()
