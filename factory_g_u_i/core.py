import subprocess
import sys
from pathlib import Path
from typing import Callable, Optional


def factory_generate(
    app_name: str,
    core_file: str = "",
    config_file: str = "",
    icon_file: str = "",
    out_dir: str = "",
    full_build: bool = False,
    progress_callback: Optional[Callable[[int], None]] = None,
) -> str:
    """Generate an app; optionally run the full build pipeline (venv -> install
    -> test -> build -> ship -> desktop shortcut)."""
    if not app_name or not app_name.strip():
        raise ValueError("App name is required.")

    factory = None
    for parent in Path(__file__).resolve().parents:
        if (parent / "factory.py").is_file():
            factory = parent / "factory.py"
            break
    if factory is None:
        raise RuntimeError("factory.py not found (walked up from this file)")

    def _run(cmd):
        return subprocess.run(cmd, capture_output=True, text=True)

    cmd = [sys.executable, str(factory), "generate", "--name", app_name.strip()]
    if core_file:
        cmd += ["--core", str(core_file)]
    if config_file:
        cmd += ["--config", str(config_file)]
    if icon_file:
        cmd += ["--icon", str(icon_file)]
    if out_dir:
        cmd += ["--out", str(out_dir)]
    cmd += ["--force"]

    if progress_callback:
        progress_callback(10)
    r1 = _run(cmd)
    if progress_callback:
        progress_callback(40)
    if r1.returncode != 0:
        raise RuntimeError((r1.stderr or r1.stdout or "generate failed").strip())

    if full_build:
        base = Path(out_dir) if out_dir else (factory.parent / "GenAPPs")
        app_path = (base / app_name.strip()).resolve()
        ship = (base / "shipped").resolve()
        cmd2 = [sys.executable, str(factory), "fullbuild",
                "--app", str(app_path), "--out", str(ship)]
        if progress_callback:
            progress_callback(50)
        r2 = _run(cmd2)
        if progress_callback:
            progress_callback(100)
        if r2.returncode != 0:
            raise RuntimeError((r2.stderr or r2.stdout or "fullbuild failed").strip())
        return (r1.stdout + "\n\n" + r2.stdout).strip()

    if progress_callback:
        progress_callback(100)
    return (r1.stdout or "Done").strip()
