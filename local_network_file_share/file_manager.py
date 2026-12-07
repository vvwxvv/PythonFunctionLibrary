import time
import threading
import sqlite3
from pathlib import Path

# Extension → directory mapping
CATEGORY_MAP = {
    ".jpg": "images", ".jpeg": "images", ".png": "images",
    ".gif": "images", ".webp": "images", ".tiff": "images",
    ".psd": "designs", ".ai": "designs", ".sketch": "designs",
    ".fig": "designs", ".xd": "designs",
    ".pdf": "docs", ".docx": "docs", ".xlsx": "docs", ".pptx": "docs",
}

THUMB_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".tiff"}
EXPIRE_DAYS = 3


class FileManager:
    def __init__(self, share_dir: Path):
        self.share_dir = share_dir
        self.db = share_dir / "gallery.db"
        self._init_db()

    # ── Categorise ────────────────────────────────────────────────────────────

    def categorize(self, filename: str) -> str:
        ext = Path(filename).suffix.lower()
        return CATEGORY_MAP.get(ext, "docs")

    # ── Thumbnails ────────────────────────────────────────────────────────────

    def make_thumb_async(self, src: Path):
        threading.Thread(target=self._make_thumb, args=(src,), daemon=True).start()

    def _make_thumb(self, src: Path):
        try:
            from PIL import Image
            if src.suffix.lower() not in THUMB_EXTS:
                return
            thumb_path = self.share_dir / "thumbs" / src.relative_to(self.share_dir)
            thumb_path.parent.mkdir(parents=True, exist_ok=True)
            with Image.open(src) as img:
                img.thumbnail((200, 200))
                # JPEG does not support transparency — convert before saving
                if img.mode in ("RGBA", "P", "LA"):
                    bg = Image.new("RGB", img.size, (255, 255, 255))
                    if img.mode == "P":
                        img = img.convert("RGBA")
                    bg.paste(img, mask=img.split()[-1] if img.mode in ("RGBA", "LA") else None)
                    img = bg
                elif img.mode != "RGB":
                    img = img.convert("RGB")
                img.save(thumb_path, "JPEG", quality=75)
        except Exception as e:
            print(f"[缩略图] 失败: {e}")

    # ── SQLite log ────────────────────────────────────────────────────────────

    def _init_db(self):
        conn = sqlite3.connect(self.db)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS logs (
                id       INTEGER PRIMARY KEY AUTOINCREMENT,
                ts       REAL,
                ip       TEXT,
                action   TEXT,
                filepath TEXT
            )
        """)
        conn.commit()
        conn.close()

    def log(self, ip: str, action: str, filepath: str):
        conn = sqlite3.connect(self.db)
        conn.execute(
            "INSERT INTO logs(ts, ip, action, filepath) VALUES(?,?,?,?)",
            (time.time(), ip, action, filepath),
        )
        conn.commit()
        conn.close()

    # ── Expiry cleanup (runs every hour) ─────────────────────────────────────

    def cleanup_loop(self):
        while True:
            self._cleanup()
            time.sleep(3600)

    def _cleanup(self):
        cutoff = time.time() - EXPIRE_DAYS * 86400
        count = 0
        for f in self.share_dir.rglob("*"):
            if f.is_file() and f.stat().st_mtime < cutoff:
                if "thumbs" not in f.parts and f.name != "gallery.db":
                    thumb = self.share_dir / "thumbs" / f.relative_to(self.share_dir)
                    if thumb.exists():
                        thumb.unlink()
                    f.unlink()
                    count += 1
        if count:
            print(f"[清理] 已删除 {count} 个过期文件 (>{EXPIRE_DAYS}天)")