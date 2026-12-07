#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Production-ready bookmarks exporter for Chrome, Edge, Brave, and Firefox.
Automatically detects installed browsers and exports each as a CSV file.

Output columns: Type, Title, Web URL
  - Type: the last folder name in the full path (e.g., "myCoins")

Output filename format: {browser}_bookmarks_{YYYY_MM_DD}.csv
"""

import csv
import json
import os
import platform
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import List, Tuple, Dict, Any


class BrowserDetector:
    """Detects supported browsers and locates their bookmark database files."""

    CHROMIUM_BASE = {
        "chrome": {
            "Windows": "AppData/Local/Google/Chrome/User Data",
            "Darwin": "Library/Application Support/Google/Chrome",
            "Linux": ".config/google-chrome",
        },
        "edge": {
            "Windows": "AppData/Local/Microsoft/Edge/User Data",
            "Darwin": "Library/Application Support/Microsoft Edge",
            "Linux": ".config/microsoft-edge",
        },
        "brave": {
            "Windows": "AppData/Local/BraveSoftware/Brave-Browser/User Data",
            "Darwin": "Library/Application Support/BraveSoftware/Brave-Browser",
            "Linux": ".config/BraveSoftware/Brave-Browser",
        },
    }

    FIREFOX_PROFILES = {
        "Windows": "AppData/Roaming/Mozilla/Firefox/Profiles",
        "Darwin": "Library/Application Support/Firefox/Profiles",
        "Linux": ".mozilla/firefox",
    }

    @classmethod
    def detect_all(cls) -> List[Dict[str, Any]]:
        browsers = []
        system = platform.system()

        for browser in ("chrome", "edge", "brave"):
            paths = cls._find_chromium_bookmarks(browser, system)
            if paths:
                browsers.append({
                    "name": browser,
                    "bookmark_file": paths[0],
                    "type": "chromium"
                })

        firefox_paths = cls._find_firefox_places(system)
        if firefox_paths:
            browsers.append({
                "name": "firefox",
                "bookmark_file": firefox_paths[0],
                "type": "firefox"
            })

        return browsers

    @classmethod
    def _find_chromium_bookmarks(cls, browser: str, system: str) -> List[str]:
        home = Path.home()
        base_rel = cls.CHROMIUM_BASE.get(browser, {}).get(system)
        if not base_rel:
            return []
        base = home / base_rel
        if not base.exists():
            return []

        candidates = []
        default = base / "Default" / "Bookmarks"
        if default.exists():
            candidates.append(str(default))
        for profile_dir in sorted(base.glob("Profile *")):
            bm = profile_dir / "Bookmarks"
            if bm.exists():
                candidates.append(str(bm))
        return candidates

    @classmethod
    def _find_firefox_places(cls, system: str) -> List[str]:
        home = Path.home()
        profiles_rel = cls.FIREFOX_PROFILES.get(system)
        if not profiles_rel:
            return []
        root = home / profiles_rel
        if not root.exists():
            return []

        results = []
        for profile_dir in root.iterdir():
            places = profile_dir / "places.sqlite"
            if places.exists():
                results.append(str(places))
        return results


class BookmarkParser:
    def parse(self, file_path: str) -> List[Tuple[str, str, str]]:
        raise NotImplementedError


class ChromiumParser(BookmarkParser):
    def parse(self, file_path: str) -> List[Tuple[str, str, str]]:
        with open(file_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        results = []

        def walk(node: dict, path_parts: List[str]):
            node_type = node.get("type")
            if node_type == "folder":
                name = node.get("name", "")
                new_path = path_parts + [name] if name else path_parts
                for child in node.get("children", []):
                    walk(child, new_path)
            elif node_type == "url":
                title = node.get("name", "")
                url = node.get("url", "")
                bookmark_type = path_parts[-1] if path_parts else ""
                results.append((bookmark_type, title, url))

        roots = data.get("roots", {})
        for root_node in roots.values():
            if isinstance(root_node, dict) and "type" in root_node:
                walk(root_node, [])
        return results


class FirefoxParser(BookmarkParser):
    def parse(self, file_path: str) -> List[Tuple[str, str, str]]:
        tmp_dir = tempfile.mkdtemp()
        tmp_path = os.path.join(tmp_dir, "places_copy.sqlite")
        try:
            shutil.copy2(file_path, tmp_path)
            for ext in ("-wal", "-shm"):
                side = file_path + ext
                if os.path.exists(side):
                    shutil.copy2(side, tmp_path + ext)

            conn = sqlite3.connect(tmp_path)
            cur = conn.cursor()

            cur.execute("SELECT id, type, fk, parent, title FROM moz_bookmarks")
            rows = cur.fetchall()

            nodes = {}
            for _id, _type, fk, parent, title in rows:
                nodes[_id] = {
                    "type": _type,
                    "fk": fk,
                    "parent": parent,
                    "title": title or "",
                }

            cur.execute("SELECT id, url FROM moz_places")
            place_urls = {pid: url for pid, url in cur.fetchall()}

            def get_folder_path(node_id: int) -> List[str]:
                parts = []
                current = node_id
                visited = set()
                while current is not None and current in nodes and current not in visited:
                    visited.add(current)
                    node = nodes[current]
                    title = node["title"]
                    if title:
                        parts.append(title)
                    current = node["parent"]
                return list(reversed(parts))

            results = []
            for _id, node in nodes.items():
                if node["type"] == 1 and node["fk"] is not None:
                    url = place_urls.get(node["fk"], "")
                    if not url:
                        continue
                    path_parts = get_folder_path(node["parent"])
                    bookmark_type = path_parts[-1] if path_parts else ""
                    title = node["title"]
                    results.append((bookmark_type, title, url))

            conn.close()
            return results
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


class BookmarkExporter:
    def __init__(self, output_dir: str):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def export(self, browser_name: str, bookmarks: List[Tuple[str, str, str]]) -> str:
        if not bookmarks:
            return ""
        timestamp = datetime.now().strftime("%Y_%m_%d")
        out_file = self.output_dir / f"{browser_name}_bookmarks_{timestamp}.csv"
        with open(out_file, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["Type", "Title", "Web URL"])
            writer.writerows(bookmarks)
        return str(out_file)


class BookmarkExporterApp:
    def __init__(self, output_dir: str):
        self.exporter = BookmarkExporter(output_dir)

    def run(self) -> Dict[str, int]:
        browsers = BrowserDetector.detect_all()
        if not browsers:
            return {}

        summary = {}
        for info in browsers:
            name = info["name"]
            file_path = info["bookmark_file"]
            parser_type = info["type"]

            try:
                if parser_type == "chromium":
                    parser = ChromiumParser()
                else:
                    parser = FirefoxParser()

                bookmarks = parser.parse(file_path)
                if bookmarks:
                    out_path = self.exporter.export(name, bookmarks)
                    summary[name] = len(bookmarks)
            except Exception:
                # Silently skip failing browsers; caller handles UI feedback
                continue
        return summary