"""
download_tracker.py — Gallery Share
────────────────────────────────────
Reusable service that tracks file download history in SQLite.
Exposes: record(), status_for(), downloaded_paths()

Usage:
    from src.assets.download_tracker import DownloadTracker
    tracker = DownloadTracker(db_path)
    tracker.record("images/photo.jpg", client_ip)
    info = tracker.status_for(["images/photo.jpg"])
    # → {"images/photo.jpg": {"count": 3, "last_ts": 1716000000.0}}
"""

import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path


class DownloadTracker:
    """Persistent download-history service backed by SQLite."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self._init_schema()

    # ── Internal helpers ──────────────────────────────────────────────────────

    @contextmanager
    def _db(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._db() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS downloads (
                    id       INTEGER PRIMARY KEY AUTOINCREMENT,
                    filepath TEXT    NOT NULL,
                    ip       TEXT    NOT NULL DEFAULT '',
                    ts       REAL    NOT NULL
                )
            """)
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_dl_filepath ON downloads(filepath)"
            )

    # ── Public API ────────────────────────────────────────────────────────────

    def record(self, filepath: str, ip: str) -> None:
        """Record one download event for a file."""
        with self._db() as conn:
            conn.execute(
                "INSERT INTO downloads (filepath, ip, ts) VALUES (?, ?, ?)",
                (str(filepath), ip, time.time()),
            )

    def status_for(self, filepaths: list) -> dict:
        """
        Return download stats for the given relative file paths.

        Returns:
            {
              "images/photo.jpg": {
                  "count":   3,
                  "last_ts": 1716000000.0
              },
              ...
            }
        Paths not found in the DB are omitted (count = 0 implied).
        """
        if not filepaths:
            return {}
        placeholders = ",".join("?" * len(filepaths))
        with self._db() as conn:
            rows = conn.execute(
                f"""
                SELECT   filepath,
                         COUNT(*)  AS count,
                         MAX(ts)   AS last_ts
                FROM     downloads
                WHERE    filepath IN ({placeholders})
                GROUP BY filepath
                """,
                list(filepaths),
            ).fetchall()
        return {
            r["filepath"]: {"count": r["count"], "last_ts": r["last_ts"]}
            for r in rows
        }

    def downloaded_paths(self) -> set:
        """Return the set of all file paths downloaded at least once."""
        with self._db() as conn:
            rows = conn.execute(
                "SELECT DISTINCT filepath FROM downloads"
            ).fetchall()
        return {r["filepath"] for r in rows}

    def recent(self, limit: int = 50) -> list:
        """Return the most recent download events (for the activity log)."""
        with self._db() as conn:
            rows = conn.execute(
                """
                SELECT filepath, ip, ts
                FROM   downloads
                ORDER  BY ts DESC
                LIMIT  ?
                """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]