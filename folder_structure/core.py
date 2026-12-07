#!/usr/bin/env python3
"""
Folder-to-Markdown Structure Generator (Production / Reusable Edition)

A reusable, importable class for generating a Markdown tree representation
of a directory structure, with configurable exclusion rules, depth limits,
and logging.

Default exclusions (easily customizable below):
    - Common virtual environments: venv, .venv, env, .env, virtualenv, appenv, pyenv, .pyenv
    - Version control: .git, .svn, .hg
    - Python caches: __pycache__, *.pyc, *.pyo
    - JavaScript: node_modules, bower_components
    - Build outputs: dist, build, target, out, bin, obj, .gradle, .idea, .vscode
    - OS junk: .DS_Store, Thumbs.db
    - Other: .pytest_cache, .coverage, htmlcov, .mypy_cache, .ruff_cache, .tox

You can override these by passing a custom `exclude_dirs` set to `TreeConfig`.
"""

from __future__ import annotations

import argparse
import fnmatch
import logging
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

# --------------------------------------------------------------------------- #
# Default exclusion sets – edit these to customise (case‑insensitive)
# --------------------------------------------------------------------------- #

DEFAULT_EXCLUDE_DIRS = {
    # Virtual environments
    "venv", ".venv", "env", ".env", "virtualenv", "appenv", "pyenv", ".pyenv",
    # Version control
    ".git", ".svn", ".hg",
    # Python caches & build
    "__pycache__", "dist", "build", "target", "out", "bin", "obj", ".gradle",
    # JS frontend
    "node_modules", "bower_components",
    # IDE / editor
    ".idea", ".vscode", ".settings", ".project",
    # Testing / coverage
    ".pytest_cache", ".coverage", "htmlcov", ".mypy_cache", ".ruff_cache", ".tox",
    # OS junk
    ".DS_Store", "Thumbs.db",
}

DEFAULT_EXCLUDE_FILES = {
    "*.pyc", "*.pyo", "*.pyd",
    "*.log", "*.tmp", "*.swp",
    ".DS_Store", "Thumbs.db",
}


# --------------------------------------------------------------------------- #
# Logging setup
# --------------------------------------------------------------------------- #

def _build_logger(verbose: bool = True) -> logging.Logger:
    """Create a stdout logger. INFO level prints per-item progress."""
    logger = logging.getLogger("folder_to_md")
    logger.handlers.clear()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO if verbose else logging.WARNING)
    logger.propagate = False
    return logger


# --------------------------------------------------------------------------- #
# Output filename derivation
# --------------------------------------------------------------------------- #

# Sentinel meaning "not explicitly set by the caller" -> auto-derive from
# the scanned folder's name. Distinct from `None`, which means "don't write
# a file at all".
_AUTO_OUTPUT = "__auto__"

# Characters that are illegal (or awkward) in filenames on Windows/macOS/Linux.
_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def _sanitize_filename_component(name: str) -> str:
    """Strip/replace characters that are unsafe in a filename."""
    name = _INVALID_FILENAME_CHARS.sub("_", name)
    name = re.sub(r"\s+", "_", name.strip())
    name = name.strip("._")  # avoid leading/trailing dots or underscores
    return name or "root"


def derive_default_output_name(root_dir: Path | str) -> str:
    """
    Build the default export filename from the scanned folder's name.

    Rule: lowercase the folder name, collapse whitespace to underscores,
    append "_file_structure.md".

        "GitHubPushApp"   -> "githubpushapp_file_structure.md"
        "My Cool Project" -> "my_cool_project_file_structure.md"

    Falls back to "root" if the folder name can't be determined (e.g. a
    drive root like "D:/" or "/").
    """
    resolved = Path(root_dir).resolve()
    name = resolved.name or resolved.anchor.strip("\\/:") or "root"
    name = _sanitize_filename_component(name).lower()
    return f"{name}_file_structure.md"


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #

@dataclass
class TreeConfig:
    """Configuration for a single tree-generation run."""

    root_dir: Path
    exclude_dirs: set[str] = field(default_factory=lambda: DEFAULT_EXCLUDE_DIRS.copy())
    exclude_files: set[str] = field(default_factory=lambda: DEFAULT_EXCLUDE_FILES.copy())
    include_hidden: bool = False           # include dotfiles/dotfolders not in exclude_dirs
    max_depth: int | None = None           # None = unlimited

    # Output file resolution:
    #   - leave unset (default)      -> auto-derived, e.g. "githubpushapp_file_structure.md"
    #   - explicit Path/str          -> used as-is
    #   - explicit None              -> no file is written
    output_file: Path | str | None = _AUTO_OUTPUT
    output_dir: Path | str | None = None   # where the auto-named file is written (default: cwd)

    verbose: bool = True
    on_item: Callable[[Path], None] | None = None  # called once per included dir/file (not on exclusions)

    def __post_init__(self) -> None:
        self.root_dir = Path(self.root_dir)
        self.exclude_dirs = {d.lower() for d in self.exclude_dirs}
        self.exclude_files = set(self.exclude_files)  # keep as set for matching

        if self.output_file == _AUTO_OUTPUT:
            filename = derive_default_output_name(self.root_dir)
            base_dir = Path(self.output_dir).expanduser() if self.output_dir else Path.cwd()
            self.output_file = base_dir / filename
        elif self.output_file is None:
            self.output_file = None
        else:
            self.output_file = Path(self.output_file).expanduser()


@dataclass
class TreeStats:
    """Summary statistics for a completed run."""

    folders: int = 0
    files: int = 0
    excluded_dirs: int = 0
    excluded_files: int = 0
    permission_errors: int = 0

    def __str__(self) -> str:
        return (
            f"{self.folders} folder(s), {self.files} file(s), "
            f"{self.excluded_dirs} folder(s) excluded, "
            f"{self.excluded_files} file(s) excluded, "
            f"{self.permission_errors} permission error(s)"
        )


@dataclass
class TreeResult:
    """Full result of a generation run."""

    markdown: str
    stats: TreeStats
    output_path: Path | None


# --------------------------------------------------------------------------- #
# Core class
# --------------------------------------------------------------------------- #

class MarkdownTreeGenerator:
    """
    Builds a Markdown bullet-list representation of a directory tree.

    Reusable as a library component: instantiate with a TreeConfig and call
    .run() to scan + write output, or .generate() to just get the Markdown
    string without writing to disk.
    """

    def __init__(self, config: TreeConfig, logger: logging.Logger | None = None):
        self.config = config
        self.logger = logger or _build_logger(config.verbose)
        self.stats = TreeStats()

    # -- public API -------------------------------------------------------- #

    def run(self) -> TreeResult:
        """Validate input, scan the tree, and write the Markdown file if configured."""
        self._validate_root()

        self.logger.info(f"Target folder: {self.config.root_dir}")
        if self.config.exclude_dirs:
            self.logger.info(f"Excluding dirs:  {', '.join(sorted(self.config.exclude_dirs))}")
        if self.config.exclude_files:
            self.logger.info(f"Excluding files: {', '.join(sorted(self.config.exclude_files))}")
        if self.config.max_depth is not None:
            self.logger.info(f"Max depth: {self.config.max_depth}")
        if self.config.output_file is not None:
            self.logger.info(f"Output file: {self.config.output_file}")
        self.logger.info("-" * 60)
        self.logger.info("Scanning...\n")

        markdown = self.generate()

        self.logger.info("-" * 60)
        self.logger.info(f"Scan complete: {self.stats}")

        output_path = None
        if self.config.output_file is not None:
            output_path = self._write_output(markdown)

        return TreeResult(markdown=markdown, stats=self.stats, output_path=output_path)

    def generate(self) -> str:
        """Scan the tree and return the Markdown content as a string (no file I/O)."""
        self.stats = TreeStats()
        lines = self._build_tree(self.config.root_dir, indent=0, depth=0)
        return "\n".join(lines)

    # -- internals ----------------------------------------------------------- #

    def _validate_root(self) -> None:
        if not self.config.root_dir.exists():
            raise FileNotFoundError(f"Folder does not exist: {self.config.root_dir}")
        if not self.config.root_dir.is_dir():
            raise NotADirectoryError(f"Not a directory: {self.config.root_dir}")

    def _is_dir_excluded(self, name: str) -> bool:
        if name.lower() in self.config.exclude_dirs:
            return True
        if not self.config.include_hidden and name.startswith(".") and name.lower() not in self.config.exclude_dirs:
            # hidden folders are excluded by default unless include_hidden=True
            return True
        return False

    def _is_file_excluded(self, name: str) -> bool:
        if not self.config.include_hidden and name.startswith("."):
            return True
        return any(fnmatch.fnmatch(name.lower(), pat.lower()) for pat in self.config.exclude_files)

    def _build_tree(self, directory: Path, indent: int, depth: int) -> list[str]:
        lines: list[str] = []

        if self.config.max_depth is not None and depth > self.config.max_depth:
            return lines

        try:
            items = sorted(
                directory.iterdir(),
                key=lambda p: (not p.is_dir(), p.name.lower()),
            )
        except PermissionError:
            self.stats.permission_errors += 1
            self.logger.warning(f"  [SKIP] Permission denied: {directory}")
            return lines

        prefix = "  " * indent + "- "

        for item in items:
            if item.is_dir():
                if self._is_dir_excluded(item.name):
                    self.stats.excluded_dirs += 1
                    self.logger.info(f"[EXCL] {item}  <-- excluded, skipping")
                    continue
                self.stats.folders += 1
                self.logger.info(f"[DIR ] {item}")
                if self.config.on_item:
                    self.config.on_item(item)
                lines.append(prefix + item.name + "/")
                lines.extend(self._build_tree(item, indent + 1, depth + 1))
            else:
                if self._is_file_excluded(item.name):
                    self.stats.excluded_files += 1
                    self.logger.info(f"[EXCL] {item}  <-- excluded, skipping")
                    continue
                self.stats.files += 1
                self.logger.info(f"[FILE] {item}")
                if self.config.on_item:
                    self.config.on_item(item)
                lines.append(prefix + item.name)

        return lines

    def _write_output(self, markdown: str) -> Path:
        output_path = self.config.output_file
        if not markdown:
            self.logger.warning("[WARN] No content to write (empty or fully excluded tree).")
            markdown = "_(empty)_"
        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(markdown, encoding="utf-8")
            self.logger.info(f"Markdown structure saved to: {output_path.resolve()}")
        except OSError as e:
            raise OSError(f"Failed to write output file '{output_path}': {e}") from e
        return output_path


# --------------------------------------------------------------------------- #
# CLI entry point
# --------------------------------------------------------------------------- #

def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate a Markdown tree of a folder's structure. "
                     "By default the output file is named after the scanned "
                     "folder, e.g. 'GitHubPushApp' -> 'githubpushapp_file_structure.md'."
    )
    parser.add_argument("root_dir", type=str, help="Path to the folder to scan")
    parser.add_argument(
        "-o", "--output", type=str, default=None,
        help="Output Markdown file path. Default: auto-derived from the "
             "scanned folder's name (e.g. 'githubpushapp_file_structure.md'). "
             "Use '-' to skip writing a file.",
    )
    parser.add_argument(
        "--output-dir", type=str, default=None,
        help="Directory to place the auto-named output file in "
             "(ignored if --output is set). Default: current working directory.",
    )
    parser.add_argument(
        "--exclude-dirs", nargs="*", default=None,
        help="Folder names to exclude (default: built-in common list). "
             "Pass an empty list to exclude nothing.",
    )
    parser.add_argument(
        "--exclude-files", nargs="*", default=[],
        help="Glob patterns of files to exclude, e.g. *.pyc *.log",
    )
    parser.add_argument(
        "--include-hidden", action="store_true",
        help="Include hidden files/folders (names starting with '.')",
    )
    parser.add_argument(
        "--max-depth", type=int, default=None,
        help="Maximum recursion depth (default: unlimited)",
    )
    parser.add_argument(
        "-q", "--quiet", action="store_true",
        help="Suppress per-item progress output (only show summary/errors)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)

    if args.output == "-":
        output_file: Path | str | None = None
    elif args.output is not None:
        output_file = args.output
    else:
        output_file = _AUTO_OUTPUT

    config_kwargs = dict(
        root_dir=args.root_dir,
        exclude_files=set(args.exclude_files),
        include_hidden=args.include_hidden,
        max_depth=args.max_depth,
        output_file=output_file,
        output_dir=args.output_dir,
        verbose=not args.quiet,
    )
    if args.exclude_dirs is not None:
        config_kwargs["exclude_dirs"] = set(args.exclude_dirs)

    config = TreeConfig(**config_kwargs)
    generator = MarkdownTreeGenerator(config)

    try:
        generator.run()
    except (FileNotFoundError, NotADirectoryError, OSError) as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    exit_code = main()
    if sys.stdin.isatty():
        try:
            input("\nPress Enter to exit...")
        except EOFError:
            pass
    sys.exit(exit_code)