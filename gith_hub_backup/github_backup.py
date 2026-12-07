"""
github_backup.py — Engine for GitHub Backup App.

Fetches all repos for the authenticated user, downloads each as ZIP,
then extracts them to a target directory.

GitHub API: uses GITHUB_TOKEN from .env
"""

from __future__ import annotations

import os
import platform
import shutil
import tempfile
import time
import zipfile
from pathlib import Path

# import requests lazily to avoid making it a hard dep for PyInstaller
IS_WINDOWS = platform.system() == "Windows"


# ── Config ── #

DEFAULT_ZIP_SUBDIR = "GitHubBackup_Zips"  # created inside the download folder


# ── Helpers ── #

def _get_token() -> str:
    from dotenv import load_dotenv
    load_dotenv()
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        raise RuntimeError("GITHUB_TOKEN is not set. Configure it in the app settings.")
    return token


def _gh_api(path: str, token: str, method: str = "GET", data: dict = None) -> dict | list:
    """Call GitHub API and return parsed JSON."""
    import requests
    url = f"https://api.github.com{path}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
    }
    kwargs = {"headers": headers, "timeout": 30}
    if data is not None:
        kwargs["json"] = data
    resp = requests.request(method, url, **kwargs)
    if resp.status_code >= 400:
        detail = resp.json().get("message", resp.text) if resp.text else resp.reason
        raise RuntimeError(f"GitHub API {resp.status_code}: {detail}")
    return resp.json()


def list_github_repos(token: str = None, progress_callback=None) -> list[dict]:
    """Fetch all repos for the authenticated user."""
    if not token:
        token = _get_token()
    pct = progress_callback or (lambda msg, p: None)

    repos = []
    page = 1
    per_page = 100
    pct("Fetching repository list...", 5)

    while True:
        data = _gh_api(f"/user/repos?per_page={per_page}&page={page}&sort=full_name", token)
        if not data:
            break
        repos.extend(data)
        if len(data) < per_page:
            break
        page += 1
        pct(f"Fetching page {page}...", min(5 + page * 2, 15))

    pct(f"Found {len(repos)} repositories", 15)
    return repos


def _sanitize_filename(name: str) -> str:
    """Remove characters that are problematic in filenames."""
    import re
    # Replace slashes, backslashes, colons, etc.
    name = re.sub(r'[\\/:*?"<>|]', '_', name)
    name = name.strip().replace(' ', '_')
    return name or "repo"


def _ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def backup_all_repos(
    download_folder: str,
    target_folder: str,
    progress_callback=None,
) -> dict:
    """
    Download all user repos as ZIP archives, keep zips in a subfolder,
    and extract each to the target folder.

    Args:
        download_folder: Where ZIP files are stored (subdir 'GitHubBackup_Zips' created here)
        target_folder: Where extracted repo folders go
        progress_callback: Callable(messsage: str, percent: int)

    Returns:
        dict with "success" bool, "message" str, "details" dict
    """
    import requests

    pct = progress_callback or (lambda msg, p: None)
    token = _get_token()

    # Validate and create folders
    dl_path = Path(download_folder).resolve()
    tgt_path = Path(target_folder).resolve()
    zip_path = _ensure_dir(dl_path / DEFAULT_ZIP_SUBDIR)
    _ensure_dir(tgt_path)

    if dl_path == tgt_path:
        return {
            "success": False,
            "message": "Download folder and target folder must be different.",
            "details": {},
        }

    pct("Starting backup...", 2)

    # Fetch all repos
    repos = list_github_repos(token, pct)
    if not repos:
        return {
            "success": False,
            "message": "No repositories found for this account.",
            "details": {},
        }

    total = len(repos)
    results = {"downloaded": 0, "extracted": 0, "errors": [], "repos": []}

    for i, repo in enumerate(repos):
        repo_name = repo["name"]
        default_branch = repo.get("default_branch", "main")
        repo_full_name = repo["full_name"]
        progress_pct = 15 + int((i / total) * 75)

        pct(f"[{i+1}/{total}] Processing {repo_name}...", progress_pct)

        # Download ZIP
        # archive_url looks like: .../{archive_format}{/ref}
        zip_url = repo.get("archive_url", "")
        if zip_url:
            zip_url = (
                zip_url.replace("{archive_format}", "zipball")
                      .replace("{/ref}", f"/{default_branch}")
            )
        else:
            zip_url = f"https://api.github.com/repos/{repo_full_name}/zipball/{default_branch}"

        zip_filename = _sanitize_filename(repo_name) + f"_{repo.get('id', '')}.zip"
        zip_filepath = zip_path / zip_filename

        try:
            # Check if already exists (skip download)
            if zip_filepath.is_file() and zip_filepath.stat().st_size > 1000:
                pct(f"[{i+1}/{total}] {repo_name}: ZIP exists, extracting...", progress_pct)
            else:
                pct(f"[{i+1}/{total}] Downloading {repo_name}...", progress_pct)
                dl_resp = requests.get(
                    zip_url,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Accept": "application/vnd.github+json",
                    },
                    stream=True,
                    timeout=60,
                )
                dl_resp.raise_for_status()

                with open(zip_filepath, "wb") as f:
                    for chunk in dl_resp.iter_content(chunk_size=8192):
                        if chunk:
                            f.write(chunk)

            results["downloaded"] += 1

            # Extract to target folder
            repo_dir = tgt_path / _sanitize_filename(repo_name)
            if repo_dir.is_dir():
                # Remove existing to replace
                shutil.rmtree(repo_dir)

            with zipfile.ZipFile(zip_filepath, "r") as zf:
                # GitHub zips have a top-level dir like "user-repo-commit"
                members = zf.namelist()
                # Find common prefix (the top-level dir)
                top_dirs = set(m.split("/")[0] for m in members if "/" in m)
                if top_dirs:
                    top_dir = list(top_dirs)[0]
                    # Extract all, strip the top directory
                    for member in members:
                        # Skip top-level dir entry itself
                        parts = member.split("/", 1)
                        if len(parts) < 2 or not parts[1]:
                            continue
                        rel_path = parts[1]
                        target = repo_dir / rel_path
                        if member.endswith("/"):
                            target.mkdir(parents=True, exist_ok=True)
                        else:
                            target.parent.mkdir(parents=True, exist_ok=True)
                            with zf.open(member) as src, open(target, "wb") as dst:
                                shutil.copyfileobj(src, dst)
                else:
                    # Flat zip (unlikely for GitHub but handle it)
                    zf.extractall(repo_dir)

            results["extracted"] += 1
            results["repos"].append(repo_name)

        except Exception as e:
            err_msg = f"{repo_name}: {e}"
            results["errors"].append(err_msg)
            print(f"[backup] ERROR: {err_msg}")

        # Small delay to avoid rate limiting
        time.sleep(0.5)

    pct("Cleaning up...", 95)

    # Summary
    success = len(results["errors"]) == 0
    if success:
        msg = (
            f"Backup complete! Downloaded {results['downloaded']} repos, "
            f"extracted {results['extracted']}.\n"
            f"ZIP files: {zip_path}\n"
            f"Extracted: {tgt_path}"
        )
    else:
        errors_short = "\n".join(results["errors"][:5])
        msg = (
            f"Backup finished with {len(results['errors'])} error(s).\n"
            f"Downloaded: {results['downloaded']} / Extracted: {results['extracted']}\n"
            f"Errors:\n{errors_short}"
        )

    pct(msg, 100)

    return {
        "success": success,
        "message": msg,
        "details": results,
    }
