from pathlib import Path
from typing import Callable, Optional


def run_task(
    input_dir: str,
    progress_callback: Optional[Callable[[int], None]] = None,
) -> int:
    """TODO: describe what this tool does.

    Contract (PYTHON_APP_FACTORY):
      - success : return a result (int or str)
      - failure : raise ValueError / RuntimeError (never silent)
      - progress: call progress_callback(percent) each step (0..100)
      - no UI imports, no __main__ block
    """
    root = Path(input_dir).resolve()
    if not root.is_dir():
        raise ValueError(f"'{input_dir}' is not a valid directory.")

    total = 1
    for i in range(total):
        # TODO: do the real work here
        if progress_callback:
            progress_callback(int((i + 1) / total * 100))

    return total
