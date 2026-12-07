"""
GitHub Push Engine
───────────────────
Core logic for initializing a local git repo, creating a GitHub repo
(via API), and pushing the selected project folder to it.
"""

import os
import re
import json
import subprocess
import logging
import shutil
import time
from pathlib import Path
from dotenv import load_dotenv

logger = logging.getLogger(__name__)

# ── Load .env ────────────────────────────────────────────────────────────

def load_env(filepath=None):
    if filepath and os.path.isfile(filepath):
        load_dotenv(filepath)
        return
    load_dotenv()


def get_github_token():
    token = os.getenv("GITHUB_TOKEN")
    if not token:
        raise ValueError("GITHUB_TOKEN is not set. Create a .env file or set the environment variable.")
    return token.strip()


def get_github_user():
    return os.getenv("GITHUB_USER", "").strip() or None


def get_github_email():
    return os.getenv("GITHUB_EMAIL", "").strip() or "user@github.local"


# ── Repository name formatter ───────────────────────────────────────────

def _format_repo_name(name):
    """
    Clean up a repository name:
      - Remove all spaces
      - Capitalize first letter (if it's a letter)
      - Replace invalid characters (anything not alnum, '-', '_', '.') with '-'
      - Strip leading/trailing hyphens
    """
    name = name.replace(" ", "")
    name = re.sub(r"[^a-zA-Z0-9_.-]", "-", name)
    name = name.strip("-")
    if name and name[0].islower():
        name = name[0].upper() + name[1:]
    return name


# ── Git availability check ──────────────────────────────────────────────

def _check_git():
    if not shutil.which("git"):
        raise RuntimeError(
            "Git is not installed or not in your system PATH.\n"
            "Please install Git from https://git-scm.com/download/win\n"
            "and make sure it's added to PATH during installation."
        )


# ── GitHub API helpers ──────────────────────────────────────────────────

GH_API_TIMEOUT_SECONDS = 60
GH_API_MAX_ATTEMPTS = 5
GH_API_RETRY_BACKOFF_SECONDS = 4


def _get_proxy():
    """Optional proxy from GH_PROXY in .env, e.g. http://127.0.0.1:7890"""
    return (os.getenv("GH_PROXY") or "").strip() or None


def _gh_opener():
    import urllib.request
    proxy = _get_proxy()
    if proxy:
        return urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    return urllib.request.build_opener()


def _gh_api(method, endpoint, data=None, token=None, timeout=GH_API_TIMEOUT_SECONDS):
    """
    Call the GitHub REST API. GET requests are retried on connection drops
    and 5xx errors (flaky VPN/proxy). Other methods are not retried, so a
    request that already reached GitHub is never sent twice.
    """
    import urllib.request
    import urllib.error
    token = token or get_github_token()
    url = f"https://api.github.com{endpoint}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "GitHubPushApp/1.0",
    }
    body = json.dumps(data).encode("utf-8") if data else None

    attempts = GH_API_MAX_ATTEMPTS if method.upper() == "GET" else 1
    last_err = None
    for attempt in range(1, attempts + 1):
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with _gh_opener().open(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")
            if e.code >= 500 and attempt < attempts:
                last_err = f"HTTP {e.code}"
            else:
                raise RuntimeError(
                    f"GitHub API {method} {endpoint} failed ({e.code}): {detail}")
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as e:
            last_err = getattr(e, "reason", None) or e
        if attempt < attempts:
            time.sleep(GH_API_RETRY_BACKOFF_SECONDS * attempt)

    raise RuntimeError(
        f"GitHub API {method} {endpoint} unreachable after {attempts} "
        f"attempt(s): {last_err}\n"
        "Check your VPN/proxy connection, or set GH_PROXY in .env.")


def _get_authenticated_user(token):
    data = _gh_api("GET", "/user", token=token)
    return data.get("login")


# ── Validate project folder ─────────────────────────────────────────────

def validate_project_folder(folder_path):
    path = Path(folder_path).expanduser().resolve()
    if not path.is_dir():
        raise NotADirectoryError(f"Project folder does not exist:\n{path}")
    items = list(path.iterdir())
    if not items:
        raise ValueError(f"Project folder is empty:\n{path}")
    return str(path)


# ── Create .gitignore if missing ────────────────────────────────────────

COMMON_GITIGNORE = """\
# Python
__pycache__/
*.py[cod]
*.so
*.egg-info/
dist/
build/
*.egg
.env
.venv/
venv/
appenv/

# macOS
.DS_Store
*.swp
*.swo

# IDE
.idea/
.vscode/
*.sublime-*

# Logs
*.log
"""


def _ensure_gitignore(folder_path):
    gitignore_path = os.path.join(folder_path, ".gitignore")
    if not os.path.exists(gitignore_path):
        with open(gitignore_path, "w", encoding="utf-8") as f:
            f.write(COMMON_GITIGNORE)
        return True
    return False


# ── Git operations ──────────────────────────────────────────────────────

def _git_process_running():
    """True if another git process appears to be running (best effort)."""
    try:
        if os.name == "nt":
            out = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq git.exe", "/FO", "CSV", "/NH"],
                capture_output=True, text=True, errors="replace", timeout=10,
            ).stdout.lower()
            return "git.exe" in out
        return subprocess.run(["pgrep", "-x", "git"], capture_output=True,
                              timeout=10).returncode == 0
    except Exception:
        return False  # can't tell -> assume stale


def _clear_stale_git_locks(cwd):
    """Remove leftover *.lock files in .git (skipped if git is running)."""
    removed = []
    git_dir = os.path.join(cwd, ".git")
    if not os.path.isdir(git_dir) or _git_process_running():
        return removed
    for root, _dirs, files in os.walk(git_dir):
        for name in files:
            if name.endswith(".lock"):
                path = os.path.join(root, name)
                try:
                    os.remove(path)
                    removed.append(path)
                except OSError:
                    pass
    return removed


def _run_git(cmd, cwd, capture_output=True, _lock_retried=False):
    try:
        result = subprocess.run(
            ["git"] + cmd,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            timeout=120,
        )
    except FileNotFoundError as e:
        raise RuntimeError(
            "Git executable not found. Please install Git and ensure it's in your PATH.\n"
            "You can download it from https://git-scm.com/download/win"
        ) from e

    if result.returncode != 0:
        err = result.stderr.strip() if result.stderr else "(no error output)"
        if (not _lock_retried and ".lock" in err
                and ("File exists" in err or "Unable to create" in err)):
            if _clear_stale_git_locks(cwd):
                return _run_git(cmd, cwd, capture_output, _lock_retried=True)
        raise RuntimeError(f"git {' '.join(cmd)} failed:\n{err}")

    out = result.stdout
    if out is None:
        return ""
    return out.strip() if capture_output else None


# ── Init, commit (with empty commit handling) ───────────────────────────

def _init_and_commit(folder_path, commit_message, default_branch="main", progress_callback=None):
    if progress_callback:
        progress_callback("Initializing git repository...", 10)

    _run_git(["init", "-b", default_branch], folder_path)
    _ensure_gitignore(folder_path)

    if progress_callback:
        progress_callback("Configuring git user...", 20)

    user = get_github_user()
    email = get_github_email()
    _run_git(["config", "user.name", user or "GitHub Push App"], folder_path)
    _run_git(["config", "user.email", email], folder_path)

    if progress_callback:
        progress_callback("Staging files...", 30)

    _run_git(["add", "-A"], folder_path)

    if progress_callback:
        progress_callback("Checking staged files...", 40)

    status = _run_git(["status", "--porcelain"], folder_path)
    if not status:
        try:
            _run_git(["rev-parse", "HEAD"], folder_path)
            if progress_callback:
                progress_callback("No new changes, repository already has commits.", 50)
            return True
        except RuntimeError:
            if progress_callback:
                progress_callback("No changes to commit, creating empty commit...", 45)
            _run_git(["commit", "--allow-empty", "-m", commit_message], folder_path)
            if progress_callback:
                progress_callback("Empty commit successful.", 55)
            return True

    if progress_callback:
        progress_callback(f"Committing with message: '{commit_message}'", 50)

    _run_git(["commit", "-m", commit_message], folder_path)

    if progress_callback:
        progress_callback("Commit successful.", 55)

    return True


# ── GitHub repo creation ─────────────────────────────────────────────────

def create_github_repo(repo_name, visibility, description="", token=None, progress_callback=None):
    token = token or get_github_token()
    if progress_callback:
        progress_callback("Fetching authenticated user...", 60)

    _get_authenticated_user(token)  # confirms token works before creating
    data = {
        "name": repo_name,
        "private": visibility == "private",
        "auto_init": False,
        "description": description or "Repository auto-created by GitHubPushApp",
    }

    if progress_callback:
        progress_callback(f"Creating {visibility} repository '{repo_name}' on GitHub...", 70)

    result = _gh_api("POST", "/user/repos", data=data, token=token)

    if progress_callback:
        progress_callback("Repository created.", 80)

    return {
        "url": result.get("html_url"),
        "ssh_url": result.get("ssh_url"),
        "clone_url": result.get("clone_url"),
    }


# ── Push (using HTTPS with token) ────────────────────────────────────────

def _setup_remote_and_push(folder_path, repo_info, branch="main", progress_callback=None, token=None):
    clone_url = repo_info.get("clone_url")
    if not clone_url:
        raise RuntimeError("No clone URL available")

    token = token or get_github_token()
    if not token:
        raise RuntimeError("GitHub token missing for authentication")

    if clone_url.startswith("https://"):
        parts = clone_url.split("://", 1)
        auth_url = f"{parts[0]}://{token}@{parts[1]}"
    else:
        auth_url = clone_url

    if progress_callback:
        progress_callback("Adding remote origin using HTTPS with token...", 85)

    try:
        _run_git(["remote", "remove", "origin"], folder_path)
    except RuntimeError:
        pass  # no existing origin, that's fine

    _run_git(["remote", "add", "origin", auth_url], folder_path)

    if progress_callback:
        progress_callback(f"Pushing to {branch} branch...", 90)

    proxy = _get_proxy()
    push_cmd = ["git"] + (["-c", f"http.proxy={proxy}"] if proxy else []) + \
               ["push", "-u", "origin", branch]
    transient = ("could not resolve host", "connection reset", "timed out",
                 "unable to access", "early eof", "remote end hung up",
                 "failed to connect", "ssl", "rpc failed")
    result = None
    for attempt in range(1, 4):
        try:
            result = subprocess.run(
                push_cmd,
                cwd=folder_path,
                capture_output=True,
                text=True,
                encoding='utf-8',
                errors='replace',
                timeout=300,
            )
        except subprocess.TimeoutExpired:
            if attempt == 3:
                raise RuntimeError("Push failed: git push timed out.")
            time.sleep(GH_API_RETRY_BACKOFF_SECONDS * attempt)
            continue
        if result.returncode == 0:
            break
        low = (result.stderr or "").lower()
        if attempt < 3 and any(m in low for m in transient):
            if progress_callback:
                progress_callback(f"Push hit a network error, retrying ({attempt}/2)...", 90)
            time.sleep(GH_API_RETRY_BACKOFF_SECONDS * attempt)
            continue
        break
    if result.returncode != 0:
        err = (result.stderr or "(no error output)").replace(token, "***").strip()
        raise RuntimeError(f"Push failed:\n{err}")

    output = result.stdout.strip() if result.stdout else ""
    if progress_callback:
        progress_callback("Push completed successfully.", 100)

    return output


# ── High-level push workflow ─────────────────────────────────────────────

def push_project(
    folder_path,
    repo_name=None,
    visibility="public",
    commit_message=None,
    description="",
    default_branch="main",
    token=None,
    progress_callback=None,
):
    # 0. Check Git installation
    try:
        _check_git()
    except Exception as e:
        if progress_callback:
            progress_callback(str(e), -1)
        return {
            "success": False,
            "repo_url": None,
            "repo_name": "unknown",
            "branch": default_branch,
            "visibility": visibility,
            "message": f"❌  {str(e)}",
            "push_output": None,
            "conflict": False,
        }

    # 1. validate folder
    try:
        folder = validate_project_folder(folder_path)
    except Exception as e:
        return {
            "success": False,
            "repo_url": None,
            "repo_name": "unknown",
            "branch": default_branch,
            "visibility": visibility,
            "message": f"❌  {e}",
            "push_output": None,
            "conflict": False,
        }

    if progress_callback:
        progress_callback(f"Validated folder: {folder}", 5)

    # 2. determine repo name
    if not repo_name:
        repo_name = os.path.basename(folder)

    # 3. format name
    repo_name = _format_repo_name(repo_name)
    if not repo_name:
        return {
            "success": False,
            "repo_url": None,
            "repo_name": "unknown",
            "branch": default_branch,
            "visibility": visibility,
            "message": "❌  Could not derive a valid repository name.",
            "push_output": None,
            "conflict": False,
        }

    if not commit_message:
        commit_message = f"Initial commit — {repo_name}"

    try:
        _init_and_commit(folder, commit_message, default_branch, progress_callback)
        repo_info = create_github_repo(repo_name, visibility, description, token, progress_callback)
        push_output = _setup_remote_and_push(folder, repo_info, default_branch, progress_callback, token)

        if progress_callback:
            progress_callback(f"Successfully pushed to {repo_info['url']}", 100)

        return {
            "success": True,
            "repo_url": repo_info["url"],
            "repo_name": repo_name,
            "branch": default_branch,
            "visibility": visibility,
            "message": f"✅  Successfully pushed to:\n{repo_info['url']}",
            "push_output": push_output,
            "conflict": False,
        }
    except Exception as e:
        error_msg = str(e)
        if "name already exists" in error_msg:
            suggested = _format_repo_name(repo_name + "_1")
            return {
                "success": False,
                "repo_url": None,
                "repo_name": repo_name,
                "branch": default_branch,
                "visibility": visibility,
                "message": f"Repository '{repo_name}' already exists on GitHub.",
                "push_output": None,
                "conflict": True,
                "suggested_name": suggested,
            }
        else:
            return {
                "success": False,
                "repo_url": None,
                "repo_name": repo_name,
                "branch": default_branch,
                "visibility": visibility,
                "message": f"❌  {error_msg}",
                "push_output": None,
                "conflict": False,
            }


# ── Dry-run ───────────────────────────────────────────────────────────────

def dry_run(folder_path, repo_name=None):
    _check_git()
    folder = validate_project_folder(folder_path)
    if not repo_name:
        repo_name = os.path.basename(folder)
    repo_name_clean = _format_repo_name(repo_name)
    return {
        "valid": True,
        "folder": folder,
        "repo_name": repo_name_clean,
        "file_count": len(list(Path(folder).rglob("*"))),
    }