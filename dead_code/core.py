#!/usr/bin/env python3
"""
dead_code_finder.py — Production-grade dead-code detector for Python / Next.js
projects, with live process reporting and an externalized JSON config.

Library usage:

    from dead_code_finder import DeadCodeFinder, FinderConfig, ConsoleProgress

    finder = DeadCodeFinder("/path/to/project", progress=ConsoleProgress())
    findings = finder.scan()            # live phase-by-phase output
    finder.print_findings()             # full dead-code listing
    finder.export_txt()                 # dead_code_<dir>_YY_MM_DD_HH_MM_SS.txt

    # silent mode for pipelines:
    finder = DeadCodeFinder(root)       # progress=None -> no output
    data = finder.scan()
    finder.to_json()

Configuration (NEW):
  All exclude rules (dirs / file patterns / extensions / Next.js entry
  conventions / "implicit alive" symbols) AND the confidence system
  (HIGH / MEDIUM labels + the reason text attached to each finding type)
  now live in an external JSON file instead of being hard-coded.

  Resolution order for the config file, first match wins:
    1. explicit `config_path=` / CLI `--config FILE`
    2. <project_root>/dead_code_finder_config.json
    3. <script_dir>/dead_code_finder_config.json
    4. <cwd>/dead_code_finder_config.json
    5. none found -> built-in defaults are used as-is

  Any key you omit from your JSON file simply falls back to the built-in
  default for that key, so you only need to specify what you want to
  change (e.g. just add one dir to `excluded_dirs`).

  Generate a starting point:
      python dead_code_finder.py --write-default-config dead_code_finder_config.json

  JSON schema (see FinderConfig.default_dict() for the exact defaults):
      {
        "excluded_dirs": [...],
        "excluded_file_patterns": [...],
        "py_extensions": [...],
        "js_extensions": [...],
        "nextjs_entry_stems": [...],
        "nextjs_entry_dirs": [...],
        "py_entry_files": [...],
        "implicit_symbols": [...],
        "confidence_labels": {"high": "HIGH", "medium": "MEDIUM"},
        "confidence_reasons": {
          "no_references": "...",
          "self_reference_only": "...",
          "orphan_module": "...",
          "orphan_file": "...",
          "dead_export_global": "...",
          "dead_export_local": "..."
        }
      }

Scope rules:
  * Only files inside SUBFOLDERS of the target directory are flagged.
    Root-level files (main app entries) are indexed as consumers — their
    imports keep symbols alive — but are never reported.
  * node_modules, .next, .env*, virtualenvs, build output, caches, lockfiles,
    *.d.ts declaration files are fully excluded (customizable via config).

Detection:
  Python  — AST-based: top-level defs cross-referenced against all name usage
            and imports project-wide. Entry files (__init__.py, main.py,
            `if __name__ == "__main__"`) are consumers only. Respects __all__
            and `_private` naming. Flags orphan modules.
  JS/TS   — Export/import graph: named + default exports, static/dynamic
            import, require(), export-star re-exports, `@/` `~/` alias
            resolution (root and src/). Next.js conventions (app/pages routes,
            layout/page/route/middleware, data-fetching exports, HTTP method
            handlers) are always alive. Star-imported files skip symbol-level
            flagging (death unprovable).

Confidence (labels/reasons come from config, defaults shown):
  HIGH   — zero references anywhere.
  MEDIUM — referenced only inside its own file; verify before removing.
"""

from __future__ import annotations

import argparse
import ast
import json
import logging
import os
import re
import sys
import time
from collections import defaultdict
from dataclasses import dataclass, asdict, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterator

__all__ = ["DeadCodeFinder", "Finding", "FinderConfig",
           "ConsoleProgress", "NullProgress"]
__version__ = "4.0.0"

logger = logging.getLogger(__name__)

DEFAULT_CONFIG_FILENAME = "src/configs/dead_code_finder_config.json"


# --------------------------------------------------------------------------- #
# Progress reporting
# --------------------------------------------------------------------------- #

class NullProgress:
    """Silent progress sink — used when no live output is wanted."""

    def phase(self, num: int, total: int, title: str) -> None: ...
    def step(self, message: str) -> None: ...
    def detail(self, message: str) -> None: ...
    def done(self, message: str) -> None: ...


class ConsoleProgress(NullProgress):
    """Prints structured, timestamped process output to a stream.

    verbose=True additionally prints per-file detail lines.
    """

    def __init__(self, stream=None, verbose: bool = False) -> None:
        self.stream = stream or sys.stdout
        self.verbose = verbose
        self._t0 = time.perf_counter()

    def _stamp(self) -> str:
        return f"{time.perf_counter() - self._t0:7.2f}s"

    def phase(self, num: int, total: int, title: str) -> None:
        print(f"\n[{self._stamp()}] ── PHASE {num}/{total}: {title} "
              + "─" * max(0, 44 - len(title)), file=self.stream, flush=True)

    def step(self, message: str) -> None:
        print(f"[{self._stamp()}]   • {message}", file=self.stream, flush=True)

    def detail(self, message: str) -> None:
        if self.verbose:
            print(f"[{self._stamp()}]       {message}",
                  file=self.stream, flush=True)

    def done(self, message: str) -> None:
        print(f"[{self._stamp()}]   ✓ {message}", file=self.stream, flush=True)


# --------------------------------------------------------------------------- #
# Configuration
# --------------------------------------------------------------------------- #

@dataclass(frozen=True)
class FinderConfig:
    """Tunable behaviour.

    Build this from an external JSON file with `FinderConfig.from_file(path)`
    (that's what DeadCodeFinder does automatically — see module docstring for
    resolution order), or construct/override it directly in code if you
    prefer. The dataclass defaults below are the built-in fallback used for
    any key missing from a JSON config file.
    """

    excluded_dirs: frozenset[str] = frozenset({
        "node_modules", ".next", ".git", ".hg", ".svn", ".idea", ".vscode",
        "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox",
        "venv", ".venv", "env", ".env", "virtualenv", "site-packages",
        "dist", "build", "out", ".turbo", ".vercel", ".cache", "coverage",
        ".output", ".nuxt", "storybook-static", ".yarn", ".pnpm-store",
    })

    excluded_file_patterns: tuple[str, ...] = (
        r"^\.env(\..*)?$",
        r".*\.env$",
        r"^(package|package-lock|yarn|pnpm-lock)\.(json|lock|yaml)$",
        r"^tsconfig.*\.json$",
        r"^next-env\.d\.ts$",
        r".*\.d\.ts$",
        r".*\.(min|bundle)\.(js|css)$",
        r"^(setup|conftest)\.py$",
    )

    py_extensions: frozenset[str] = frozenset({".py"})
    js_extensions: frozenset[str] = frozenset(
        {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"})

    nextjs_entry_stems: frozenset[str] = frozenset({
        "page", "layout", "loading", "error", "not-found", "template",
        "default", "route", "middleware", "instrumentation",
        "global-error", "opengraph-image", "twitter-image", "icon",
        "apple-icon", "sitemap", "robots", "manifest",
        "_app", "_document", "_error", "404", "500",
        "next.config", "tailwind.config", "postcss.config", "jest.config",
        "vitest.config", "playwright.config", "babel.config", "eslint.config",
    })
    nextjs_entry_dirs: frozenset[str] = frozenset({"pages", "api"})

    py_entry_files: frozenset[str] = frozenset({
        "__init__.py", "__main__.py", "main.py", "app.py",
        "manage.py", "wsgi.py", "asgi.py",
    })

    implicit_symbols: frozenset[str] = frozenset({
        "__init__", "__main__", "__all__", "__version__", "main",
        "default", "getServerSideProps", "getStaticProps", "getStaticPaths",
        "getInitialProps", "generateMetadata", "generateStaticParams",
        "generateViewport", "metadata", "viewport", "revalidate", "dynamic",
        "dynamicParams", "fetchCache", "runtime", "preferredRegion",
        "maxDuration", "config", "middleware",
        "GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS",
    })

    # ---- confidence system (label text + reason text), customizable ------
    confidence_labels: dict[str, str] = field(default_factory=lambda: {
        "high": "HIGH",
        "medium": "MEDIUM",
    })
    confidence_reasons: dict[str, str] = field(default_factory=lambda: {
        "no_references": "no references anywhere in project",
        "self_reference_only":
            "only referenced inside its own file; verify before removing",
        "orphan_module": "module never imported by any file",
        "orphan_file": "file never imported anywhere",
        "dead_export_global": "exported symbol never imported or referenced",
        "dead_export_local":
            "exported but never imported; referenced only locally",
    })

    # ---- convenience accessors -------------------------------------------

    def compiled_file_patterns(self) -> list[re.Pattern]:
        return [re.compile(p) for p in self.excluded_file_patterns]

    @property
    def high(self) -> str:
        """The (customizable) label used for HIGH-confidence findings."""
        return self.confidence_labels.get("high", "HIGH")

    @property
    def medium(self) -> str:
        """The (customizable) label used for MEDIUM-confidence findings."""
        return self.confidence_labels.get("medium", "MEDIUM")

    def reason(self, key: str) -> str:
        """The (customizable) reason text for a given finding-type key."""
        return self.confidence_reasons.get(key, key)

    # ---- JSON config file support ----------------------------------------

    @staticmethod
    def default_dict() -> dict:
        """Built-in defaults as a plain, JSON-serializable dict."""
        d = FinderConfig()
        return {
            "excluded_dirs": sorted(d.excluded_dirs),
            "excluded_file_patterns": list(d.excluded_file_patterns),
            "py_extensions": sorted(d.py_extensions),
            "js_extensions": sorted(d.js_extensions),
            "nextjs_entry_stems": sorted(d.nextjs_entry_stems),
            "nextjs_entry_dirs": sorted(d.nextjs_entry_dirs),
            "py_entry_files": sorted(d.py_entry_files),
            "implicit_symbols": sorted(d.implicit_symbols),
            "confidence_labels": dict(d.confidence_labels),
            "confidence_reasons": dict(d.confidence_reasons),
        }

    @staticmethod
    def write_default(path: str | os.PathLike) -> Path:
        """Write the built-in defaults to `path` as pretty JSON. Returns Path."""
        out = Path(path)
        out.write_text(
            json.dumps(FinderConfig.default_dict(), indent=2,
                       ensure_ascii=False) + "\n",
            encoding="utf-8")
        return out

    @classmethod
    def from_file(cls, path: str | os.PathLike | None) -> "FinderConfig":
        """
        Build a FinderConfig from a JSON file, deep-merged over the
        built-in defaults: any key you omit falls back to the default for
        that key. `path=None` or a nonexistent path -> pure built-in
        defaults (no error).
        """
        merged = cls.default_dict()
        if path is not None:
            p = Path(path)
            if p.is_file():
                try:
                    user_cfg = json.loads(p.read_text(encoding="utf-8"))
                except json.JSONDecodeError as e:
                    raise ValueError(
                        f"invalid JSON in config file {p}: {e}") from e
                if not isinstance(user_cfg, dict):
                    raise ValueError(
                        f"config file {p} must contain a JSON object")
                merged = cls._deep_merge(merged, user_cfg)
        return cls._build(merged)

    @staticmethod
    def _deep_merge(base: dict, override: dict) -> dict:
        out = dict(base)
        for k, v in override.items():
            if (k in ("confidence_labels", "confidence_reasons")
                    and isinstance(v, dict) and isinstance(out.get(k), dict)):
                out[k] = {**out[k], **v}
            else:
                out[k] = v
        return out

    @classmethod
    def _build(cls, d: dict) -> "FinderConfig":
        return cls(
            excluded_dirs=frozenset(d.get("excluded_dirs", [])),
            excluded_file_patterns=tuple(d.get("excluded_file_patterns", [])),
            py_extensions=frozenset(d.get("py_extensions", [".py"])),
            js_extensions=frozenset(d.get("js_extensions", [])),
            nextjs_entry_stems=frozenset(d.get("nextjs_entry_stems", [])),
            nextjs_entry_dirs=frozenset(d.get("nextjs_entry_dirs", [])),
            py_entry_files=frozenset(d.get("py_entry_files", [])),
            implicit_symbols=frozenset(d.get("implicit_symbols", [])),
            confidence_labels=(dict(d.get("confidence_labels", {}))
                               or {"high": "HIGH", "medium": "MEDIUM"}),
            confidence_reasons=dict(d.get("confidence_reasons", {})),
        )


@dataclass
class Finding:
    """A single dead-code result."""
    name: str
    kind: str            # function | class | variable | export | file
    file: str            # project-relative path
    line: int
    language: str        # python | javascript
    confidence: str      # config.high / config.medium label text
    reason: str


# --------------------------------------------------------------------------- #
# Python AST visitor
# --------------------------------------------------------------------------- #

class _PyVisitor(ast.NodeVisitor):
    def __init__(self) -> None:
        self.used: set[str] = set()
        self.imported: set[str] = set()
        self.imported_modules: set[str] = set()
        self.defined: list[tuple[str, str, int]] = []
        self.dunder_all: set[str] = set()
        self.has_main_guard = False

    def collect(self, tree: ast.Module) -> None:
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.defined.append((node.name, "function", node.lineno))
            elif isinstance(node, ast.ClassDef):
                self.defined.append((node.name, "class", node.lineno))
            elif isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        if t.id == "__all__":
                            self.dunder_all |= self._str_list(node.value)
                        else:
                            self.defined.append(
                                (t.id, "variable", node.lineno))
            elif isinstance(node, ast.If) and self._is_main_guard(node):
                self.has_main_guard = True
        self.visit(tree)

    @staticmethod
    def _is_main_guard(node: ast.If) -> bool:
        t = node.test
        return (isinstance(t, ast.Compare)
                and isinstance(t.left, ast.Name) and t.left.id == "__name__")

    @staticmethod
    def _str_list(node: ast.AST) -> set[str]:
        out: set[str] = set()
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            for el in node.elts:
                if isinstance(el, ast.Constant) and isinstance(el.value, str):
                    out.add(el.value)
        return out

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load):
            self.used.add(node.id)
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        self.used.add(node.attr)
        self.generic_visit(node)

    def visit_Import(self, node: ast.Import) -> None:
        for a in node.names:
            self.imported_modules.add(a.name)
            self.used.add((a.asname or a.name).split(".")[0])
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module:
            self.imported_modules.add(node.module)
        for a in node.names:
            self.imported.add(a.name)
            self.used.add(a.asname or a.name)
        self.generic_visit(node)


# --------------------------------------------------------------------------- #
# JS/TS regex machinery
# --------------------------------------------------------------------------- #

_RE_EXPORT_NAMED = re.compile(
    r"^\s*export\s+(?:async\s+)?(?:default\s+)?"
    r"(?:function\s*\*?|class|const|let|var|type|interface|enum)\s+"
    r"([A-Za-z_$][\w$]*)", re.MULTILINE)
_RE_EXPORT_BRACE = re.compile(r"^\s*export\s*\{([^}]+)\}", re.MULTILINE)
_RE_EXPORT_STAR_FROM = re.compile(r"""export\s*\*\s*from\s*['"]([^'"]+)['"]""")
_RE_IMPORT = re.compile(
    r"""import\s+(?:type\s+)?(.+?)\s+from\s*['"]([^'"]+)['"]""", re.DOTALL)
_RE_IMPORT_BARE = re.compile(r"""import\s*['"]([^'"]+)['"]""")
_RE_DYNAMIC_IMPORT = re.compile(r"""import\s*\(\s*['"]([^'"]+)['"]\s*\)""")
_RE_REQUIRE = re.compile(r"""require\s*\(\s*['"]([^'"]+)['"]\s*\)""")
_RE_LINE_COMMENT = re.compile(r"//[^\n]*")
_RE_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_RE_IDENT = re.compile(r"\b([A-Za-z_$][\w$]*)\b")


def _strip_comments(src: str) -> str:
    return _RE_LINE_COMMENT.sub("", _RE_BLOCK_COMMENT.sub("", src))


# --------------------------------------------------------------------------- #
# Main class
# --------------------------------------------------------------------------- #

class DeadCodeFinder:
    """
    Reusable dead-code detector with live process reporting and an
    externalized JSON config (exclude rules + confidence labels/reasons).

    Args:
        root:        project directory to scan.
        config:      a FinderConfig instance — if given, takes priority
                     over `config_path` / auto-detection.
        progress:    progress sink. ConsoleProgress() for live output,
                     None / NullProgress() for silence.
        config_path: explicit path to a JSON config file. If omitted,
                     DeadCodeFinder auto-detects
                     "dead_code_finder_config.json" in (in order) the
                     project root, next to this script, or the cwd; if
                     none is found, built-in defaults are used.

    Lifecycle:
        finder = DeadCodeFinder(root, progress=ConsoleProgress(verbose=True))
        finder.scan()
        finder.print_findings()
        finder.export_txt()
    """

    PHASES = 4

    def __init__(self, root: str | os.PathLike,
                 config: FinderConfig | None = None,
                 progress: NullProgress | None = None,
                 config_path: str | os.PathLike | None = None) -> None:
        self.root = Path(root).resolve()
        if not self.root.is_dir():
            raise NotADirectoryError(f"not a directory: {self.root}")
        self.progress = progress or NullProgress()

        resolved_config_path = config_path or self._auto_config_path()
        self._config_path = resolved_config_path
        self.config = config if config is not None else \
            FinderConfig.from_file(resolved_config_path)

        self._file_patterns = self.config.compiled_file_patterns()

        self.findings: list[Finding] = []
        self.py_files: list[Path] = []
        self.js_files: list[Path] = []
        self._root_level: set[str] = set()
        self._skipped_dirs = 0
        self._skipped_files = 0
        self._scanned = False

    def _auto_config_path(self) -> Path | None:
        """Search project root, script dir, then cwd for the default config."""
        candidates = [
            self.root / DEFAULT_CONFIG_FILENAME,
            Path(__file__).resolve().parent / DEFAULT_CONFIG_FILENAME,
            Path.cwd() / DEFAULT_CONFIG_FILENAME,
        ]
        for c in candidates:
            if c.is_file():
                return c
        return None

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #

    def scan(self) -> list[Finding]:
        """Run full analysis with phase-by-phase progress. Returns findings."""
        pg = self.progress

        pg.phase(1, self.PHASES, "FILE DISCOVERY")
        pg.step(f"config source: "
                f"{self._config_path if self._config_path else 'built-in defaults'}")
        self._discover()
        pg.step(f"scan root: {self.root}")
        pg.step(f"excluded dirs skipped: {self._skipped_dirs}   "
                f"excluded files skipped: {self._skipped_files}")
        pg.step(f"root-level consumer files (never flagged): "
                f"{len(self._root_level)}")
        for rl in sorted(self._root_level):
            pg.detail(f"consumer: {rl}")
        pg.done(f"collected {len(self.py_files)} Python + "
                f"{len(self.js_files)} JS/TS files in subfolders scope")

        self.findings = []

        pg.phase(2, self.PHASES, "PYTHON ANALYSIS (AST)")
        self._analyze_python()
        py_count = sum(1 for f in self.findings if f.language == "python")
        pg.done(f"Python analysis complete — {py_count} findings")

        pg.phase(3, self.PHASES, "JS/TS ANALYSIS (import graph)")
        self._analyze_javascript()
        js_count = len(self.findings) - py_count
        pg.done(f"JS/TS analysis complete — {js_count} findings")

        pg.phase(4, self.PHASES, "RESULT COMPILATION")
        before = len(self.findings)
        self.findings = [f for f in self.findings
                         if f.file not in self._root_level]
        dropped = before - len(self.findings)
        if dropped:
            pg.step(f"dropped {dropped} findings pointing at root-level files")
        self.findings.sort(key=lambda f: (f.file, f.line))
        high = sum(1 for f in self.findings if f.confidence == self.config.high)
        pg.done(f"total findings: {len(self.findings)} "
                f"({high} {self.config.high}, "
                f"{len(self.findings) - high} {self.config.medium}) "
                f"across {len({f.file for f in self.findings})} files")

        self._scanned = True
        logger.info("scan complete: %d findings in %s",
                    len(self.findings), self.root)
        return self.findings

    def print_findings(self, stream=None) -> None:
        """Print every finding, grouped by file, plus summary."""
        print(self.render_report(), file=stream or sys.stdout)

    def dead_file_paths(self, absolute: bool = False) -> list[str]:
        """Unique file paths containing dead code, sorted."""
        self._require_scan()
        rels = sorted({f.file for f in self.findings})
        return [str(self.root / r) for r in rels] if absolute else rels

    def export_txt(self, output_dir: str | os.PathLike | None = None,
                   absolute_paths: bool = True,
                   detailed: bool = False,
                   dead_files_only: bool = False) -> Path | None:
        """
        Write dead-code file paths to a TXT report.

        Default format is machine-consumable: PURE file paths only,
        one absolute path per line, no headers, no annotations —
        ready to be read by downstream delete/fix functions.

        Filename: dead_code_<dir_name>_YY_MM_DD_HH_MM_SS.txt
        (dir name lowercased, spaces -> underscores)

        Args:
            output_dir:      where to write (default: project root).
            absolute_paths:  absolute (default) or project-relative paths.
            detailed:        True -> annotated report (headers + per-finding
                             lines) instead of pure paths.
            dead_files_only: True -> list only fully-dead files
                             (kind == 'file': orphans never imported),
                             excluding files that merely contain some
                             dead symbols. Safer input for auto-delete.

        Returns the written Path, or None when there are no findings.
        """
        self._require_scan()
        if not self.findings:
            self.progress.step("no findings — TXT export skipped")
            return None

        out_dir = Path(output_dir).resolve() if output_dir else self.root
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / self._txt_filename()

        if detailed:
            content = self._render_detailed_txt(absolute_paths)
        else:
            if dead_files_only:
                rels = sorted({f.file for f in self.findings
                               if f.kind == "file"})
            else:
                rels = sorted({f.file for f in self.findings})
            paths = [str(self.root / r) if absolute_paths else r
                     for r in rels]
            content = "\n".join(paths) + "\n"

        out_path.write_text(content, encoding="utf-8")
        self.progress.done(f"TXT report written: {out_path}")
        logger.info("TXT report written: %s", out_path)
        return out_path

    def _render_detailed_txt(self, absolute_paths: bool) -> str:
        by_file: dict[str, list[Finding]] = defaultdict(list)
        for f in self.findings:
            by_file[f.file].append(f)
        lines: list[str] = [
            f"# dead code report — {self.root}",
            f"# generated: {datetime.now().isoformat(timespec='seconds')}",
            f"# files with dead code: {len(by_file)}   "
            f"findings: {len(self.findings)}",
            "",
        ]
        for rel in sorted(by_file):
            lines.append(str(self.root / rel) if absolute_paths else rel)
            for f in by_file[rel]:
                lines.append(f"    [{f.confidence}] L{f.line} {f.kind} "
                             f"{f.name} — {f.reason}")
            lines.append("")
        return "\n".join(lines)

    def render_report(self) -> str:
        """Full human-readable report of ALL findings as a string."""
        self._require_scan()
        out: list[str] = [
            "",
            "═" * 72,
            f"DEAD CODE REPORT — {self.root.name}",
            f"path    : {self.root}",
            f"scanned : {len(self.py_files)} Python files, "
            f"{len(self.js_files)} JS/TS files",
            "═" * 72,
        ]
        if not self.findings:
            out.append("No dead code detected. ✓")
            return "\n".join(out)

        by_file: dict[str, list[Finding]] = defaultdict(list)
        for f in self.findings:
            by_file[f.file].append(f)

        n = 0
        for file, items in sorted(by_file.items()):
            out.append(f"\n  {file}  ({len(items)} findings)")
            for d in items:
                n += 1
                tag = "●" if d.confidence == self.config.high else "○"
                out.append(f"    {n:>3}. {tag} [{d.confidence:6}] "
                           f"L{d.line:<4} {d.kind:<9} {d.name}")
                out.append(f"           └─ {d.reason}")
        high = sum(1 for f in self.findings if f.confidence == self.config.high)
        out += ["\n" + "═" * 72,
                f"TOTAL: {len(self.findings)} findings in {len(by_file)} files"
                f"   —   {high} {self.config.high}, "
                f"{len(self.findings) - high} {self.config.medium}",
                f"● {self.config.high} — safe-to-review deletions   "
                f"○ {self.config.medium} — verify before removing",
                "═" * 72]
        return "\n".join(out)

    def to_dict(self) -> list[dict]:
        self._require_scan()
        return [asdict(f) for f in self.findings]

    def to_json(self, **kwargs) -> str:
        kwargs.setdefault("indent", 2)
        kwargs.setdefault("ensure_ascii", False)
        return json.dumps(self.to_dict(), **kwargs)

    def filter(self, min_confidence: str = "medium") -> list[Finding]:
        """'high' -> only HIGH findings; 'medium' -> everything."""
        self._require_scan()
        if min_confidence.lower() == "high":
            return [f for f in self.findings if f.confidence == self.config.high]
        return list(self.findings)

    # ------------------------------------------------------------------ #
    # Internals — naming / guards
    # ------------------------------------------------------------------ #

    def _txt_filename(self) -> str:
        dir_slug = re.sub(r"\s+", "_", self.root.name).lower()
        dir_slug = re.sub(r"[^\w\-]", "_", dir_slug)
        ts = datetime.now().strftime("%y_%m_%d_%H_%M_%S")
        return f"dead_code_{dir_slug}_{ts}.txt"

    def _require_scan(self) -> None:
        if not self._scanned:
            raise RuntimeError("call scan() first")

    # ------------------------------------------------------------------ #
    # Internals — discovery
    # ------------------------------------------------------------------ #

    def _is_excluded_file(self, name: str) -> bool:
        return any(p.match(name) for p in self._file_patterns)

    def _walk(self) -> Iterator[tuple[Path, bool]]:
        cfg = self.config
        for dirpath, dirnames, filenames in os.walk(self.root):
            kept = [d for d in sorted(dirnames)
                    if d not in cfg.excluded_dirs and not d.startswith(".")]
            self._skipped_dirs += len(dirnames) - len(kept)
            dirnames[:] = kept
            cur = Path(dirpath)
            at_root = cur.resolve() == self.root
            for fn in sorted(filenames):
                if self._is_excluded_file(fn):
                    self._skipped_files += 1
                    continue
                p = cur / fn
                if p.suffix in cfg.py_extensions | cfg.js_extensions:
                    yield p, at_root

    def _discover(self) -> None:
        self.py_files, self.js_files = [], []
        self._root_level = set()
        self._skipped_dirs = self._skipped_files = 0
        for path, at_root in self._walk():
            if at_root:
                self._root_level.add(str(path.relative_to(self.root)))
            if path.suffix in self.config.py_extensions:
                self.py_files.append(path)
            else:
                self.js_files.append(path)

    # ------------------------------------------------------------------ #
    # Internals — Python analysis
    # ------------------------------------------------------------------ #

    def _analyze_python(self) -> None:
        cfg, pg = self.config, self.progress
        per_file: dict[str, _PyVisitor] = {}
        used_per_file: dict[str, set[str]] = {}
        imported_syms: set[str] = set()
        imported_mods: set[str] = set()

        pg.step(f"parsing {len(self.py_files)} Python files "
                f"(definitions + usage index)")
        for path in self.py_files:
            rel = str(path.relative_to(self.root))
            try:
                tree = ast.parse(
                    path.read_text(encoding="utf-8", errors="replace"))
            except SyntaxError as e:
                pg.step(f"⚠ syntax error, skipped: {rel} ({e.msg}, "
                        f"line {e.lineno})")
                logger.warning("syntax error, skipped: %s (%s)", rel, e)
                continue
            v = _PyVisitor()
            v.collect(tree)
            per_file[rel] = v
            used_per_file[rel] = v.used
            imported_syms |= v.imported
            imported_mods |= v.imported_modules
            pg.detail(f"parsed {rel}: {len(v.defined)} defs, "
                      f"{len(v.used)} names used, "
                      f"{len(v.imported_modules)} imports"
                      + ("  [entry: __main__ guard]" if v.has_main_guard
                         else ""))

        pg.step("cross-referencing definitions against project-wide usage")
        for rel, v in per_file.items():
            path = self.root / rel
            if path.name in cfg.py_entry_files or v.has_main_guard:
                pg.detail(f"skip (entry point / consumer only): {rel}")
                continue
            for name, kind, line in v.defined:
                if (name in cfg.implicit_symbols or name.startswith("_")
                        or name in v.dunder_all):
                    continue
                used_elsewhere = name in imported_syms or any(
                    name in uses for f, uses in used_per_file.items()
                    if f != rel)
                if used_elsewhere:
                    continue
                if name in v.used:
                    f = Finding(name, kind, rel, line, "python", cfg.medium,
                                cfg.reason("self_reference_only"))
                else:
                    f = Finding(name, kind, rel, line, "python", cfg.high,
                                cfg.reason("no_references"))
                self.findings.append(f)
                pg.step(f"DEAD [{f.confidence}] {rel}:{line} "
                        f"{kind} '{name}'")

        pg.step("checking for orphan modules (never imported)")
        for path in self.py_files:
            rel = str(path.relative_to(self.root))
            if path.name in cfg.py_entry_files:
                continue
            v = per_file.get(rel)
            if v and v.has_main_guard:
                continue
            if not (self._py_module_names(path) & imported_mods):
                self.findings.append(Finding(
                    path.stem, "file", rel, 1, "python", cfg.high,
                    cfg.reason("orphan_module")))
                pg.step(f"DEAD [{cfg.high}] orphan module: {rel}")

    def _py_module_names(self, path: Path) -> set[str]:
        parts = path.relative_to(self.root).with_suffix("").parts
        names = {".".join(parts[i:]) for i in range(len(parts))}
        names.add(parts[-1])
        return names

    # ------------------------------------------------------------------ #
    # Internals — JS/TS analysis
    # ------------------------------------------------------------------ #

    def _is_nextjs_entry(self, path: Path) -> bool:
        cfg = self.config
        if path.stem in cfg.nextjs_entry_stems:
            return True
        parts = path.relative_to(self.root).parts
        return any(p in cfg.nextjs_entry_dirs for p in parts[:-1])

    def _resolve_import(self, spec: str, importer: Path,
                        file_set: set[Path],
                        alias_roots: list[Path]) -> Path | None:
        bases: list[Path] = []
        if spec.startswith("."):
            bases.append((importer.parent / spec).resolve())
        elif spec.startswith(("@/", "~/")):
            bases += [(ar / spec[2:]).resolve() for ar in alias_roots]
        elif spec.startswith("/"):
            bases.append((self.root / spec.lstrip("/")).resolve())
        else:
            return None
        for base in bases:
            for cand in self._candidates(base):
                if cand in file_set:
                    return cand
        return None

    def _candidates(self, base: Path) -> Iterator[Path]:
        if base.suffix in self.config.js_extensions:
            yield base
            return
        for ext in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"):
            yield Path(str(base) + ext)
        for ext in (".ts", ".tsx", ".js", ".jsx"):
            yield base / f"index{ext}"

    def _analyze_javascript(self) -> None:
        cfg, pg = self.config, self.progress
        file_set = {p.resolve() for p in self.js_files}
        alias_roots = [self.root]
        if (self.root / "src").is_dir():
            alias_roots.append((self.root / "src").resolve())
            pg.step("alias roots: project root + src/ (for '@/', '~/')")
        else:
            pg.step("alias root: project root (for '@/', '~/')")

        exports: dict[Path, list[tuple[str, int]]] = {}
        sources: dict[Path, str] = {}
        imported_files: set[str] = set()
        star_imported: set[str] = set()
        imported_symbols: dict[str, set[str]] = defaultdict(set)
        idents_per_file: dict[str, set[str]] = {}

        pg.step(f"pass 1/2 — indexing exports & imports in "
                f"{len(self.js_files)} JS/TS files")
        for path in self.js_files:
            rel = str(path.relative_to(self.root))
            try:
                src = _strip_comments(
                    path.read_text(encoding="utf-8", errors="replace"))
            except OSError as e:
                pg.step(f"⚠ unreadable, skipped: {rel} ({e})")
                logger.warning("unreadable, skipped: %s (%s)", path, e)
                continue
            sources[path] = src
            rp = path.resolve()

            exps: list[tuple[str, int]] = []
            for m in _RE_EXPORT_NAMED.finditer(src):
                exps.append((m.group(1), src[:m.start()].count("\n") + 1))
            for m in _RE_EXPORT_BRACE.finditer(src):
                tail = src[m.end():m.end() + 40].split("\n")[0]
                if "from" in tail:
                    continue
                for part in m.group(1).split(","):
                    name = part.strip().split(" as ")[-1].strip()
                    if name and name != "default":
                        exps.append((name,
                                     src[:m.start()].count("\n") + 1))
            exports[rp] = exps

            n_imports = 0
            for m in _RE_IMPORT.finditer(src):
                clause, spec = m.group(1), m.group(2)
                target = self._resolve_import(spec, path, file_set,
                                              alias_roots)
                if not target:
                    continue
                n_imports += 1
                imported_files.add(str(target))
                if "*" in clause:
                    star_imported.add(str(target))
                if "{" in clause:
                    for n in re.findall(r"[{,]\s*([A-Za-z_$][\w$]*)",
                                        "{" + clause):
                        imported_symbols[str(target)].add(n)
                default_name = clause.split("{")[0].strip().strip(",")
                if default_name and not default_name.startswith("*"):
                    imported_symbols[str(target)].add("default")
            for regex in (_RE_IMPORT_BARE, _RE_DYNAMIC_IMPORT,
                          _RE_REQUIRE, _RE_EXPORT_STAR_FROM):
                for m in regex.finditer(src):
                    target = self._resolve_import(
                        m.group(1), path, file_set, alias_roots)
                    if target:
                        n_imports += 1
                        imported_files.add(str(target))
                        star_imported.add(str(target))

            idents_per_file[str(rp)] = set(_RE_IDENT.findall(src))
            pg.detail(f"indexed {rel}: {len(exps)} exports, "
                      f"{n_imports} resolved imports"
                      + ("  [Next.js entry]" if self._is_nextjs_entry(path)
                         else ""))

        pg.step("pass 2/2 — flagging dead exports & orphan files")
        for path in self.js_files:
            rp = path.resolve()
            rel = str(path.relative_to(self.root))
            if self._is_nextjs_entry(path):
                pg.detail(f"skip (framework entry): {rel}")
                continue

            if str(rp) not in imported_files:
                self.findings.append(Finding(
                    path.stem, "file", rel, 1, "javascript", cfg.high,
                    cfg.reason("orphan_file")))
                pg.step(f"DEAD [{cfg.high}] orphan file: {rel}")
                continue
            if str(rp) in star_imported:
                pg.detail(f"skip (star-imported, symbols unprovable): {rel}")
                continue

            src = sources.get(path, "")
            syms = imported_symbols.get(str(rp), set())
            for name, line in exports.get(rp, []):
                if name in cfg.implicit_symbols or name in syms:
                    continue
                used_elsewhere = any(
                    name in ids for f, ids in idents_per_file.items()
                    if f != str(rp))
                if used_elsewhere:
                    continue
                local_uses = len(
                    re.findall(rf"\b{re.escape(name)}\b", src)) - 1
                if local_uses > 0:
                    f = Finding(name, "export", rel, line, "javascript",
                                cfg.medium, cfg.reason("dead_export_local"))
                else:
                    f = Finding(name, "export", rel, line, "javascript",
                                cfg.high, cfg.reason("dead_export_global"))
                self.findings.append(f)
                pg.step(f"DEAD [{f.confidence}] {rel}:{line} "
                        f"export '{name}'")


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Dead code finder for Python + Next.js projects")
    ap.add_argument("directory", nargs="?", default=None,
                    help="project root directory (not required when using "
                         "--write-default-config)")
    ap.add_argument("--config", default=None, metavar="FILE",
                    help="JSON config file for exclude rules & confidence "
                         "labels/reasons. Default: auto-detect "
                         "'dead_code_finder_config.json' in the project "
                         "root, next to this script, or cwd; else "
                         "built-in defaults.")
    ap.add_argument("--write-default-config", metavar="FILE",
                    help="write the built-in default config as JSON to "
                         "FILE and exit (use as a starting point to "
                         "customize, then pass it back via --config)")
    ap.add_argument("--json", action="store_true",
                    help="machine-readable findings to stdout "
                         "(suppresses progress & report)")
    ap.add_argument("--min-confidence", choices=["high", "medium"],
                    default="medium")
    ap.add_argument("--txt-dir", default=None, metavar="DIR",
                    help="where to write the TXT report "
                         "(default: project root)")
    ap.add_argument("--no-txt", action="store_true", help="skip TXT export")
    ap.add_argument("--relative", action="store_true",
                    help="relative paths in TXT (default: absolute)")
    ap.add_argument("--detailed-txt", action="store_true",
                    help="annotated TXT report instead of pure paths")
    ap.add_argument("--dead-files-only", action="store_true",
                    help="TXT lists only fully-dead files (orphans), "
                         "safe for auto-delete pipelines")
    ap.add_argument("-q", "--quiet", action="store_true",
                    help="suppress live progress output")
    ap.add_argument("-v", "--verbose", action="store_true",
                    help="per-file detail lines in progress output")
    args = ap.parse_args(argv)

    if args.write_default_config:
        out = FinderConfig.write_default(args.write_default_config)
        print(f"default config written to: {out}")
        return 0

    if not args.directory:
        ap.error("the following arguments are required: directory")

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(levelname)s %(message)s")

    silent = args.json or args.quiet
    progress = NullProgress() if silent else ConsoleProgress(
        verbose=args.verbose)

    try:
        finder = DeadCodeFinder(args.directory, progress=progress,
                                config_path=args.config)
    except NotADirectoryError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    except ValueError as e:
        # bad/invalid JSON in --config
        print(f"error: {e}", file=sys.stderr)
        return 2

    finder.scan()
    finder.findings = finder.filter(args.min_confidence)

    if args.json:
        print(finder.to_json())
    else:
        finder.print_findings()

    if finder.findings and not args.no_txt:
        txt = finder.export_txt(output_dir=args.txt_dir,
                                absolute_paths=not args.relative,
                                detailed=args.detailed_txt,
                                dead_files_only=args.dead_files_only)
        if txt and args.json:
            print(f"TXT report: {txt}", file=sys.stderr)

    return 1 if finder.findings else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:
        # output piped to head/less that closed early — exit cleanly
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        sys.exit(0)