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
from pathlib import Path
from dotenv import load_dotenv

logger = logging.getLogger(__name__)

# ── Load .env ──────────────────────────────────────────────────────────────────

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


# ── Repository name formatter ─────────────────────────────────────────────────

def _format_repo_name(name):
    """
    Clean up a repository name:
      - Remove all spaces
      - Capitalize first letter (if it's a letter)
      - Replace invalid characters (anything not alnum, '-', '_', '.') with '-'
      - Strip leading/trailing hyphens
    """
    # Remove spaces
    name = name.replace(" ", "")
    # Replace invalid characters with '-'
    name = re.sub(r"[^a-zA-Z0-9_.-]", "-", name)
    # Remove leading/trailing hyphens
    name = name.strip("-")
    # Capitalize first letter if present and lowercase
    if name and name[0].islower():
        name = name[0].upper() + name[1:]
    return name


# ── Git availability check ────────────────────────────────────────────────────

def _check_git():
    if not shutil.which("git"):
        raise RuntimeError(
            "Git is not installed or not in your system PATH.\n"
            "Please install Git from https://git-scm.com/download/win\n"
            "and make sure it's added to PATH during installation."
        )


# ── GitHub API helpers ─────────────────────────────────────────────────────────

def _gh_api(method, endpoint, data=None, token=None):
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
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub API {method} {endpoint} failed ({e.code}): {detail}")


def _get_authenticated_user(token):
    data = _gh_api("GET", "/user", token=token)
    return data.get("login")


# ── Validate project folder ────────────────────────────────────────────────────

def validate_project_folder(folder_path):
    path = Path(folder_path).expanduser().resolve()
    if not path.is_dir():
        raise NotADirectoryError(f"Project folder does not exist:\n{path}")
    items = list(path.iterdir())
    if not items:
        raise ValueError(f"Project folder is empty:\n{path}")
    return str(path)


# ── Create .gitignore if missing ───────────────────────────────────────────────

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


# ── Git operations ─────────────────────────────────────────────────────────────

def _run_git(cmd, cwd, capture_output=True):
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
        raise RuntimeError(f"git {' '.join(cmd)} failed:\n{err}")

    out = result.stdout
    if out is None:
        return ""
    return out.strip() if capture_output else None


# ── Init, commit (with empty commit handling) ────────────────────────────────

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
        # No changes to commit.
        # Check if there is already at least one commit.
        try:
            _run_git(["rev-parse", "HEAD"], folder_path)
            # HEAD exists → there is a commit, we can skip committing.
            if progress_callback:
                progress_callback("No new changes, repository already has commits.", 50)
            return True
        except RuntimeError:
            # No commit exists – create an empty commit so we have something to push.
            if progress_callback:
                progress_callback("No changes to commit, creating empty commit...", 45)
            _run_git(["commit", "--allow-empty", "-m", commit_message], folder_path)
            if progress_callback:
                progress_callback("Empty commit successful.", 55)
            return True

    # Normal commit with changes
    if progress_callback:
        progress_callback(f"Committing with message: '{commit_message}'", 50)

    _run_git(["commit", "-m", commit_message], folder_path)

    if progress_callback:
        progress_callback("Commit successful.", 55)

    return True


# ── GitHub repo creation ───────────────────────────────────────────────────────

def create_github_repo(repo_name, visibility, description="", token=None, progress_callback=None):
    token = token or get_github_token()
    if progress_callback:
        progress_callback("Fetching authenticated user...", 60)

    user = _get_authenticated_user(token)
    data = {
        "name": repo_name,
        "private": visibility == "private",
        "auto_init": False,
        "description": description or f"Repository auto-created by GitHubPushApp",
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


# ── Push (using HTTPS with token) ─────────────────────────────────────────────

def _setup_remote_and_push(folder_path, repo_info, branch="main", progress_callback=None, token=None):
    # Use HTTPS clone URL and embed token for authentication
    clone_url = repo_info.get("clone_url")
    if not clone_url:
        raise RuntimeError("No clone URL available")

    token = token or get_github_token()
    if not token:
        raise RuntimeError("GitHub token missing for authentication")

    # Insert token into URL: https://TOKEN@github.com/user/repo.git
    if clone_url.startswith("https://"):
        parts = clone_url.split("://", 1)
        auth_url = f"{parts[0]}://{token}@{parts[1]}"
    else:
        # Fallback: unlikely, but keep as is
        auth_url = clone_url

    if progress_callback:
        progress_callback("Adding remote origin using HTTPS with token...", 85)

    # Remove any existing origin to avoid conflicts
    try:
        _run_git(["remote", "remove", "origin"], folder_path)
    except RuntimeError:
        pass  # ignore if no origin

    _run_git(["remote", "add", "origin", auth_url], folder_path)

    if progress_callback:
        progress_callback(f"Pushing to {branch} branch...", 90)

    # Push using the authenticated remote
    result = subprocess.run(
        ["git", "push", "-u", "origin", branch],
        cwd=folder_path,
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        timeout=300,
    )
    if result.returncode != 0:
        err = result.stderr.strip() if result.stderr else "(no error output)"
        raise RuntimeError(f"Push failed:\n{err}")

    output = result.stdout.strip() if result.stdout else ""
    if progress_callback:
        progress_callback("Push completed successfully.", 100)

    return output


# ── High-level push workflow ──────────────────────────────────────────────────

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
    folder = validate_project_folder(folder_path)
    if progress_callback:
        progress_callback(f"Validated folder: {folder}", 5)

    # 2. determine repo name
    if not repo_name:
        repo_name = os.path.basename(folder)

    # 3. format name: remove spaces, capitalize, clean invalid chars
    repo_name = _format_repo_name(repo_name)
    if not repo_name:
        raise ValueError("Could not derive a valid repository name.")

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
            # Conflict: repo name exists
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


# ── Dry-run ───────────────────────────────────────────────────────────────────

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