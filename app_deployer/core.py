"""
App Deploy Engine
──────────────────
Package a shell-family project folder into a Windows desktop app:

    1. Derive the app name from the selected project folder
       ("GitHubUpdateApp" -> "GitHubUpdate": trailing 'App' is stripped).
    2. Run PyInstaller (--onedir, --clean) on the project's main.py,
       sending dist/ and build/ into  {output_dir}/{Name}Program/
       (default output_dir: D:/ProgramData).
    3. If the project has a .env file, copy it directly next to the
       built .exe (NOT via --add-data — see _deploy_env_file below).
    4. Create a desktop shortcut named exactly "{Name}.lnk" — created
       programmatically, so Windows never appends the " - 快捷方式"
       suffix. Any old "{Name} - 快捷方式.lnk" left on the desktop is
       removed automatically.

Result: after one run, the app icon sits on the desktop, double-click
to launch.
"""

import os
import re
import shutil
import subprocess
import sys
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# ── Customization ─────────────────────────────────────────────────────────────

DEFAULT_OUTPUT_DIR   = r"D:\ProgramData"   # used when no export folder chosen
DEFAULT_ENTRY_SCRIPT = "main.py"           # script PyInstaller builds
ICON_CANDIDATES      = [                   # searched inside the project folder
    "static/favicon.ico",
    "static/icon.ico",
    "static/cover.ico",
    "favicon.ico",
]
ENV_CANDIDATES       = [                   # searched inside the project folder
    ".env",
    "env/.env",
    "config/.env",
]
PYINSTALLER_TIMEOUT  = 900                 # seconds

# ── Internal helper (MUST be defined before app_deployer) ──────────────────

def _fail(message):
    """Return a failure result dict."""
    logger.error("%s", message)
    return {
        "success": False,
        "app_name": None,
        "program_dir": None,
        "exe_path": None,
        "shortcut_path": None,
        "env_deployed": False,
        "message": message,
    }

# ── Name derivation ───────────────────────────────────────────────────────────

def derive_app_name(project_dir):
    """
    Folder name -> app name:
      - take the folder's base name
      - remove spaces
      - strip invalid filename characters
      - strip ONE trailing 'App' / 'app' ("GitHubUpdateApp" -> "GitHubUpdate")
    """
    name = os.path.basename(str(Path(project_dir).resolve()))
    name = name.replace(" ", "")
    name = re.sub(r"[^a-zA-Z0-9_.-]", "", name)
    if len(name) > 3 and name.lower().endswith("app"):
        name = name[:-3]
    return name or "MyApp"

# ── Small helpers ─────────────────────────────────────────────────────────────

def _find_icon(project_dir):
    for rel in ICON_CANDIDATES:
        p = Path(project_dir) / rel
        if p.is_file():
            return str(p)
    static = Path(project_dir) / "static"
    if static.is_dir():
        icos = sorted(static.glob("*.ico"))
        if icos:
            return str(icos[0])
    return None


def _find_env_file(project_dir):
    """Return the first .env file found in the project, or None."""
    for rel in ENV_CANDIDATES:
        p = Path(project_dir) / rel
        if p.is_file():
            return p
    return None


def _find_pyinstaller():
    """Prefer `python -m PyInstaller` from the current env, else PATH."""
    try:
        r = subprocess.run(
            [sys.executable, "-m", "PyInstaller", "--version"],
            capture_output=True, text=True, timeout=30)
        if r.returncode == 0:
            return [sys.executable, "-m", "PyInstaller"]
    except Exception:
        pass
    exe = shutil.which("pyinstaller")
    if exe:
        return [exe]
    raise RuntimeError(
        "PyInstaller not found.\n"
        "Install it in this environment first:  pip install pyinstaller")

def _desktop_dir():
    """Real desktop path (handles OneDrive-redirected desktops on Windows)."""
    if os.name == "nt":
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "[Environment]::GetFolderPath('Desktop')"],
                capture_output=True, text=True, timeout=30)
            p = (r.stdout or "").strip()
            if p and os.path.isdir(p):
                return p
        except Exception:
            pass
    return str(Path.home() / "Desktop")

# ── .env deployment ────────────────────────────────────────────────────────────
#
# Why this is a plain file copy and NOT `--add-data`:
#
#   --add-data bundles the file into PyInstaller's internal payload
#   (the _internal/ folder in modern onedir builds). That means:
#     - rotating a token requires a full rebuild
#     - the exact internal location has shifted across PyInstaller
#       versions, which is a common source of "works in one version,
#       breaks in the next" bugs
#     - secrets end up copied into build/ and the .spec file's
#       working tree, which is easy to accidentally leave lying around
#
#   A direct copy into dist/{Name}/.env sits right next to the .exe,
#   exactly where a frozen app's APP_DIR (sys.executable's parent)
#   resolves to. It's editable after deploy with no rebuild needed,
#   and it's a single obvious file a user can find and update.

def _deploy_env_file(project_dir, exe_dir, progress_callback=None):
    """
    If the project has a .env file, copy it next to the built exe.
    Returns the destination path, or None if no .env was found.
    """
    src = _find_env_file(project_dir)
    if not src:
        return None

    dest = Path(exe_dir) / ".env"
    try:
        shutil.copy2(str(src), str(dest))
    except OSError as e:
        # Don't fail the whole deploy over this — just surface it.
        if progress_callback:
            progress_callback(f".env copy failed: {e}", -1)
        logger.warning("Failed to copy .env into %s: %s", exe_dir, e)
        return None

    if progress_callback:
        progress_callback(f"Copied .env -> {dest}", 92)
    return str(dest)

# ── Desktop shortcut (no 快捷方式 suffix) ─────────────────────────────────────

def create_desktop_shortcut(exe_path, name, icon_path=None):
    """
    Create '{name}.lnk' on the desktop pointing at exe_path.
    Because the shortcut is created programmatically with an exact
    filename, Windows does NOT add the ' - 快捷方式' suffix. Any old
    '{name} - 快捷方式.lnk' from manual copying is deleted.
    """
    if os.name != "nt":
        raise RuntimeError("Desktop shortcuts are only supported on Windows.")

    desktop = _desktop_dir()
    lnk_path = os.path.join(desktop, f"{name}.lnk")
    icon = icon_path or exe_path
    workdir = str(Path(exe_path).parent)

    # remove Windows-style '- 快捷方式' leftovers for this app
    for leftover in Path(desktop).glob(f"{name}*快捷方式*.lnk"):
        try:
            leftover.unlink()
        except OSError:
            pass

    ps = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$s = $ws.CreateShortcut('{lnk_path}'); "
        f"$s.TargetPath = '{exe_path}'; "
        f"$s.WorkingDirectory = '{workdir}'; "
        f"$s.IconLocation = '{icon}'; "
        "$s.Save()"
    )
    r = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps],
        capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        err = (r.stderr or "").strip() or "(no error output)"
        raise RuntimeError(f"Shortcut creation failed:\n{err}")
    return lnk_path

# ── Main deploy workflow ──────────────────────────────────────────────────────

def app_deployer(
    project_dir,
    output_dir="",
    make_shortcut=True,
    entry_script=DEFAULT_ENTRY_SCRIPT,
    app_name=None,
    progress_callback=None,
):
    """
    Build the project into {output_dir}/{Name}Program/ and put a clean
    shortcut on the desktop. If the project has a .env file, it is
    copied next to the built exe automatically.

    progress_callback signature: (message: str, percent: int)

    Returns:
        {"success", "app_name", "program_dir", "exe_path",
         "shortcut_path", "env_deployed", "message"}
    """
    def report(msg, pct):
        logger.info("%s", msg)
        if progress_callback:
            progress_callback(msg, pct)

    # 1. validate project + entry script -------------------------------------
    project = Path(project_dir).expanduser().resolve()
    if not project.is_dir():
        return _fail(f"Project folder does not exist:\n{project}")
    entry = project / entry_script
    if not entry.is_file():
        return _fail(f"Entry script not found:\n{entry}")

    # 2. derive name ----------------------------------------------------------
    name = app_name or derive_app_name(project)
    report(f"App name: {name}", 5)

    # 3. output layout: {output_dir}/{Name}Program/{dist,build} ---------------
    out_root = Path(output_dir or DEFAULT_OUTPUT_DIR).expanduser()
    program_dir = out_root / f"{name}Program"
    dist_dir = program_dir / "dist"
    work_dir = program_dir / "build"
    try:
        program_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        return _fail(f"Cannot create output folder:\n{program_dir}\n{e}")
    report(f"Output: {program_dir}", 10)

    # 4. detect optional inputs: icon + .env -----------------------------------
    icon = _find_icon(project)
    env_src = _find_env_file(project)
    if env_src:
        report(f"Found .env: {env_src} (will deploy alongside exe)", 12)

    try:
        pyinstaller = _find_pyinstaller()
    except RuntimeError as e:
        return _fail(str(e))

    sep = ";" if os.name == "nt" else ":"
    cmd = pyinstaller + [
        "--onedir",
        "--noconfirm",
        "--clean",
        "--name", name,
        "--distpath", str(dist_dir),
        "--workpath", str(work_dir),
        "--specpath", str(program_dir),
    ]
    if icon:
        cmd += ["--icon", icon]

    # ★ FIX: use absolute path for source folder to avoid specpath confusion ★
    static_src = project / "static"
    if static_src.is_dir():
        cmd += ["--add-data", f"{str(static_src)}{sep}static"]

    # NOTE: .env is deliberately NOT added via --add-data.
    # See _deploy_env_file() for why — it's copied post-build instead,
    # directly into the exe's folder, once we know exactly where that is.

    cmd.append(str(entry))

    report("Running PyInstaller (this takes a while)...", 20)

    # ---- REAL‑TIME STREAMING of PyInstaller output ----
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(project),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        output_lines = []
        for line in proc.stdout:
            line = line.rstrip()
            output_lines.append(line)
            logger.info("[PyInstaller] %s", line)
        proc.wait(timeout=PYINSTALLER_TIMEOUT)
        returncode = proc.returncode
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        return _fail(f"PyInstaller timed out after {PYINSTALLER_TIMEOUT}s.")
    except FileNotFoundError as e:
        return _fail(f"Could not launch PyInstaller:\n{e}")
    except Exception as e:
        return _fail(f"Unexpected error while running PyInstaller:\n{e}")
    # ----------------------------------------------------

    if returncode != 0:
        tail = "\n".join(output_lines[-12:]) if output_lines else "(no output)"
        return _fail(f"PyInstaller failed (exit code {returncode}):\n{tail}")

    report("Build finished.", 75)

    # 5. locate the exe ---------------------------------------------------------
    exe_name = f"{name}.exe" if os.name == "nt" else name
    exe_path = dist_dir / name / exe_name
    if not exe_path.is_file():
        return _fail(f"Build reported success but exe not found:\n{exe_path}")

    # 6. deploy .env next to the exe (if one was found) -------------------------
    env_deployed_path = None
    if env_src:
        report("Deploying .env next to built exe...", 88)
        env_deployed_path = _deploy_env_file(
            project, exe_path.parent, progress_callback=report)

    # 7. desktop shortcut -------------------------------------------------------
    shortcut_path = None
    if make_shortcut:
        report("Creating desktop shortcut...", 93)
        try:
            shortcut_path = create_desktop_shortcut(
                str(exe_path), name, icon_path=icon or str(exe_path))
        except Exception as e:
            report(f"Shortcut failed: {e}", 95)

    report("Deploy completed.", 100)
    return {
        "success": True,
        "app_name": name,
        "program_dir": str(program_dir),
        "exe_path": str(exe_path),
        "shortcut_path": shortcut_path,
        "env_deployed": bool(env_deployed_path),
        "message": (
            f"Deployed '{name}'\n"
            f"Program: {program_dir}\n"
            f"Exe: {exe_path}"
            + (f"\n.env deployed: {env_deployed_path}"
               if env_deployed_path else
               "\n(no .env found in project — skipped)")
            + (f"\nDesktop shortcut: {Path(shortcut_path).name}"
               if shortcut_path else "\n(no desktop shortcut created)")),
    }