import ast
import os
import sys
from pathlib import Path
from typing import Callable, Optional

SKIP_DIRS = {
    "venv", ".venv", "env", ".env", "virtualenv",
    "site-packages", "dist-packages",
    "build", "dist", ".eggs",
    "__pycache__", ".git", ".hg", ".svn",
    ".tox", ".nox", ".mypy_cache", ".pytest_cache",
    "node_modules",
}

FALLBACK_MAP = {
    "PIL": "Pillow",
    "cv2": "opencv-python",
    "sklearn": "scikit-learn",
    "skimage": "scikit-image",
    "yaml": "PyYAML",
    "bs4": "beautifulsoup4",
    "dateutil": "python-dateutil",
    "dotenv": "python-dotenv",
    "jwt": "PyJWT",
    "OpenSSL": "pyOpenSSL",
    "Crypto": "pycryptodome",
    "serial": "pyserial",
    "usb": "pyusb",
    "magic": "python-magic",
    "docx": "python-docx",
    "pptx": "python-pptx",
    "fitz": "PyMuPDF",
    "pkg_resources": "setuptools",
    "google": "protobuf",
    "attr": "attrs",
    "zmq": "pyzmq",
    "MySQLdb": "mysqlclient",
    "psycopg2": "psycopg2-binary",
    "pymongo": "pymongo",
    "redis": "redis",
    "requests": "requests",
    "flask": "Flask",
    "django": "Django",
    "PyQt5": "PyQt5",
    "PyQt6": "PyQt6",
    "PySide2": "PySide2",
    "PySide6": "PySide6",
    "wx": "wxPython",
    "tkinter": None,
    "numpy": "numpy",
    "pandas": "pandas",
    "scipy": "scipy",
    "matplotlib": "matplotlib",
    "seaborn": "seaborn",
    "plotly": "plotly",
    "tqdm": "tqdm",
    "click": "click",
    "rich": "rich",
    "colorama": "colorama",
    "lxml": "lxml",
    "html5lib": "html5lib",
    "openpyxl": "openpyxl",
    "xlrd": "xlrd",
    "xlwt": "xlwt",
    "xlsxwriter": "XlsxWriter",
    "pytest": "pytest",
    "setuptools": "setuptools",
    "pip": "pip",
    "wheel": "wheel",
}

PY2_MODULES = {
    "HTMLParser", "ConfigParser", "Queue", "dummy_thread",
    "cPickle", "cStringIO", "StringIO", "urllib2", "urlparse",
    "httplib", "Tkinter", "tkMessageBox", "tkFileDialog",
    "thread", "commands", "anydbm", "dbhash", "whichdb",
    "xmlrpclib", "Cookie", "cookielib", "copy_reg",
    "repr", "robotparser", "sets", "SocketServer",
    "BaseHTTPServer", "SimpleHTTPServer", "CGIHTTPServer",
    "htmlentitydefs", "HTMLParser", "markupbase",
    "UserDict", "UserList", "UserString", "exceptions",
    "md5", "sha", "new", "popen2", "mimetools", "MimeWriter",
    "multifile", "rfc822", "statvfs", "sunaudio", "timing",
    "toaiff", "user", "ihooks", "imputil", "linuxaudiodev",
    "mutex", "popen2", "posixfile", "sre", "strop",
}

STDLIB_FALLBACK = {
    "os", "sys", "re", "json", "math", "time", "datetime", "pathlib",
    "typing", "collections", "itertools", "functools", "subprocess",
    "threading", "socket", "logging", "argparse", "csv", "sqlite3",
    "urllib", "http", "email", "html", "xml", "unittest", "asyncio",
    "io", "abc", "copy", "pickle", "random", "string", "struct",
    "hashlib", "hmac", "base64", "uuid", "tempfile", "shutil", "glob",
    "traceback", "warnings", "weakref", "contextlib", "dataclasses",
    "enum", "importlib", "inspect", "operator", "statistics", "decimal",
    "fractions", "secrets", "ssl", "select", "signal", "stat",
    "sysconfig", "platform", "getpass", "getopt", "textwrap", "pprint",
    "difflib", "filecmp", "fnmatch", "linecache", "tokenize", "token",
    "keyword", "ast", "dis", "gc", "atexit", "code", "codeop",
    "compileall", "py_compile", "pdb", "profile", "pstats", "timeit",
    "trace", "doctest", "test", "unittest", "concurrent", "multiprocessing",
    "queue", "sched", "selectors", "socketserver", "ssl", "asynchat",
    "asyncore", "binascii", "bisect", "calendar", "cmath", "configparser",
    "contextvars", "crypt", "curses", "dbm", "errno", "faulthandler",
    "fcntl", "ftplib", "gettext", "graphlib", "grp", "gzip", "heapq",
    "imaplib", "imghdr", "imp", "ipaddress", "mailbox", "mailcap",
    "marshal", "mimetypes", "mmap", "modulefinder", "msilib", "msvcrt",
    "netrc", "nis", "nntplib", "numbers", "optparse", "ossaudiodev",
    "parser", "pickletools", "pipes", "pkgutil", "platform", "plistlib",
    "poplib", "posix", "pty", "pwd", "pyclbr", "pydoc", "readline",
    "reprlib", "resource", "rlcompleter", "runpy", "shelve", "shlex",
    "smtpd", "smtplib", "sndhdr", "spwd", "sqlite3", "stringprep",
    "sunau", "symtable", "sysconfig", "tabnanny", "tarfile", "telnetlib",
    "termios", "this", "tkinter", "token", "traceback", "tracemalloc",
    "tty", "turtle", "turtledemo", "types", "unicodedata", "uu", "venv",
    "warnings", "wave", "weakref", "webbrowser", "winreg", "winsound",
    "wsgiref", "xdrlib", "xmlrpc", "zipapp", "zipfile", "zipimport",
    "zlib", "zoneinfo",
}


def _build_stdlib_set() -> set:
    stdlib = set(getattr(sys, "stdlib_module_names", ()))
    stdlib |= STDLIB_FALLBACK
    return stdlib


def _extract_imports(file_path: Path) -> set:
    try:
        source = file_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return set()
    try:
        tree = ast.parse(source, filename=str(file_path))
    except SyntaxError:
        return set()

    modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                continue
            if node.module:
                modules.add(node.module.split(".")[0])
    return modules


def _collect_local_modules(app_dir: Path) -> set:
    local = set()
    for entry in app_dir.iterdir():
        if entry.is_file() and entry.suffix == ".py":
            local.add(entry.stem)
        elif entry.is_dir() and (entry / "__init__.py").exists():
            local.add(entry.name)
    return local


def _resolve_package(module: str, distributions: dict) -> Optional[str]:
    if module in distributions:
        candidates = distributions[module]
        if candidates:
            return candidates[0]
    if module in FALLBACK_MAP:
        return FALLBACK_MAP[module]
    return None


def _get_version(package: str) -> Optional[str]:
    try:
        from importlib.metadata import version
        return version(package)
    except Exception:
        return None


def run(
    root: str,
    dry_run: bool = False,
    overwrite: bool = True,
    progress_callback: Optional[Callable[[int], None]] = None,
) -> str:
    """Scan a folder of Python apps and write pinned requirements.txt into each.

    Args:
        root: Root directory to scan for app folders (folders containing main.py).
        dry_run: If True, compute results but do not write any files.
        overwrite: If False, skip app folders that already contain requirements.txt.
        progress_callback: Optional callback receiving integer progress 0..100.

    Returns:
        A human-readable summary string with counts of scanned/written/skipped folders.

    Raises:
        ValueError: If root does not exist or is not a directory.
        RuntimeError: If importlib.metadata is unavailable.
    """
    root_path = Path(root).resolve()
    if not root_path.exists():
        raise ValueError(f"Root path does not exist: {root_path}")
    if not root_path.is_dir():
        raise ValueError(f"Root path is not a directory: {root_path}")

    try:
        from importlib.metadata import packages_distributions, version as _version
    except ImportError as exc:
        raise RuntimeError(
            "importlib.metadata is unavailable; Python 3.8+ is required."
        ) from exc

    if progress_callback:
        progress_callback(0)

    app_dirs = []
    for dirpath, dirnames, filenames in os.walk(root_path):
        dirnames[:] = [
            d for d in dirnames
            if d not in SKIP_DIRS and not d.endswith(".egg-info")
        ]
        if "main.py" in filenames:
            app_dirs.append(Path(dirpath))

    if progress_callback:
        progress_callback(10)

    stdlib = _build_stdlib_set()
    distributions = packages_distributions()

    written = 0
    skipped_no_imports = 0
    skipped_existing = 0
    total = len(app_dirs)

    for idx, app_dir in enumerate(app_dirs, 1):
        req_file = app_dir / "requirements.txt"

        if not overwrite and req_file.exists():
            skipped_existing += 1
            if progress_callback:
                progress_callback(10 + int(80 * idx / max(total, 1)))
            continue

        local_modules = _collect_local_modules(app_dir)

        all_imports = set()
        for py_file in app_dir.rglob("*.py"):
            if any(part in SKIP_DIRS for part in py_file.parts):
                continue
            all_imports |= _extract_imports(py_file)

        third_party = set()
        for mod in all_imports:
            if not mod:
                continue
            if mod in stdlib:
                continue
            if mod in PY2_MODULES:
                continue
            if mod in local_modules:
                continue
            if mod.startswith("_"):
                continue
            third_party.add(mod)

        resolved = {}
        for mod in third_party:
            pkg = _resolve_package(mod, distributions)
            if pkg is None:
                continue
            if pkg in stdlib or pkg in PY2_MODULES:
                continue
            ver = _get_version(pkg)
            if ver is None:
                continue
            resolved[pkg] = ver

        if not resolved:
            skipped_no_imports += 1
            if progress_callback:
                progress_callback(10 + int(80 * idx / max(total, 1)))
            continue

        lines = [f"{pkg}=={ver}" for pkg, ver in sorted(resolved.items())]
        content = "\n".join(lines) + "\n"

        if not dry_run:
            with open(req_file, "w", encoding="utf-8") as fh:
                fh.write(content)

        written += 1
        if progress_callback:
            progress_callback(10 + int(80 * idx / max(total, 1)))

    if progress_callback:
        progress_callback(100)

    verb = "would write" if dry_run else "wrote"
    return (
        f"Scanned {total} app folders; {verb} {written} requirements.txt files; "
        f"skipped {skipped_no_imports} (no third-party imports), "
        f"{skipped_existing} (existing requirements.txt)."
    )
