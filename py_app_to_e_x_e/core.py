import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable, Optional, Union

PathLike = Union[str, Path]

_MIN_FREE_BYTES = 500 * 1024 * 1024
_DEFAULT_TIMEOUT = 1800


def _report(cb: Optional[Callable[[int, str], None]], pct: int, msg: str) -> None:
    if cb is not None:
        cb(int(pct), msg)


def _read_command(cmd_file: Path) -> str:
    try:
        raw = cmd_file.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raw = cmd_file.read_text(encoding="latin-1")
    # strip line continuations and comments
    raw = raw.replace("\\\r\n", " ").replace("\\\n", " ")
    lines = []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        lines.append(stripped)
    text = " ".join(lines).strip()
    if not text:
        raise ValueError(f"'{cmd_file}' is empty or contains no command.")
    return text


def _parse_args(command: str) -> list:
    try:
        tokens = shlex.split(command, posix=False)
    except ValueError as exc:
        raise ValueError(f"Could not parse build command: {exc}") from exc
    # normalize quoting artifacts
    tokens = [t[1:-1] if len(t) >= 2 and t[0] == t[-1] and t[0] in "\"'" else t
              for t in tokens]
    if not tokens:
        raise ValueError("Build command is empty after parsing.")
    # strip leading launcher tokens
    low = [t.lower() for t in tokens]
    if low[0] in ("pyinstaller", "pyinstaller.exe"):
        tokens = tokens[1:]
    elif len(tokens) >= 3 and low[0] in ("python", "python.exe", "py") \
            and low[1] == "-m" and low[2] in ("pyinstaller",):
        tokens = tokens[3:]
    elif len(tokens) >= 2 and low[0] in ("python", "python.exe", "py") \
            and low[1].endswith("pyinstaller.exe"):
        tokens = tokens[2:]
    if not tokens:
        raise ValueError("Build command has no arguments after the PyInstaller launcher.")
    return tokens


def _extract_flag(args: list, flag: str) -> Optional[str]:
    for i, tok in enumerate(args):
        if tok == flag and i + 1 < len(args):
            return args[i + 1]
        if tok.startswith(flag + "="):
            return tok[len(flag) + 1:]
    return None


def _ensure_flag(args: list, flag: str) -> None:
    if flag not in args:
        args.append(flag)


def _find_entry_stem(args: list) -> Optional[str]:
    for tok in args:
        if tok.startswith("-"):
            continue
        if tok.lower().endswith(".spec"):
            return Path(tok).stem
        if tok.lower().endswith(".py"):
            return Path(tok).stem
    return None


def _find_icon(app_dir: Path, app_name: str) -> Optional[Path]:
    candidates = [
        app_dir / f"{app_name}.ico",
        app_dir / "icon.ico",
        app_dir / "app.ico",
    ]
    for c in candidates:
        if c.is_file():
            return c
    for p in app_dir.glob("*.ico"):
        return p
    return None


def _create_shortcut(target_exe: Path, shortcut_path: Path, icon: Optional[Path],
                     workdir: Path) -> None:
    # Use PowerShell WScript.Shell to create a .lnk on Windows.
    icon_line = f"$s.IconLocation = '{icon}';" if icon else ""
    ps = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$s = $ws.CreateShortcut('{shortcut_path}'); "
        f"$s.TargetPath = '{target_exe}'; "
        f"$s.WorkingDirectory = '{workdir}'; "
        f"{icon_line} "
        "$s.Save();"
    )
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
        capture_output=True, text=True, check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"Failed to create desktop shortcut: {result.stderr.strip() or result.stdout.strip()}"
        )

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

    def _report(pct, msg=""):
        if progress_callback:
            try:
                progress_callback(int(pct), msg)
            except TypeError:
                progress_callback(int(pct))

    _report(0, "Validating inputs")
    src = Path(app_dir)
    if not src.is_dir():
        raise ValueError(f"'{app_dir}' is not a directory.")
    name = app_name or src.name
    out = Path(output_dir)

    _report(10, "Building with PyInstaller")
    dist = build_exe.build(src, name)

    _report(60, "Deploying")
    target = build_exe.deploy(dist, out, name)

    _report(80, "Locating executable")
    exes = list(target.glob("*.exe")) or list(target.rglob("*.exe"))
    if not exes:
        raise RuntimeError(f"No .exe found in '{target}'.")
    exe = exes[0]

    shortcut_note = "shortcut not requested"
    if create_shortcut:
        icon = Path(icon_path) if icon_path else None
        lnk = build_exe.make_shortcut(exe, build_exe.base_name(name), icon)
        shortcut_note = f"shortcut created at '{lnk}'" if lnk else "shortcut not created"

    _report(100, "Done")
    return f"Built '{name}' -> '{exe}'; deployed to '{target}'; {shortcut_note}."
