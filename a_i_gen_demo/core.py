from pathlib import Path
from typing import Callable, Optional


def run_task(input_dir: str, recursive: bool = True,
             progress_callback: Optional[Callable[[int], None]] = None) -> int:
    """Mock core function (no DeepSeek call)."""
    root = Path(input_dir).resolve()
    if not root.is_dir():
        raise ValueError(f'{input_dir} is not a directory')
    return 1
