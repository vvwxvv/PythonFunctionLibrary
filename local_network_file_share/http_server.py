"""
http_server.py  —  Gallery Share
UI served from web/index.html; JS modules from web/js/*.js
"""

import os
import threading
import traceback
from pathlib import Path
from flask import Flask, request, jsonify, send_file, Response

# ── Path resolution ───────────────────────────────────────────────────────────
_HERE    = Path(__file__).resolve().parent   # src/assets/
_WEB_DIR = _HERE.parent.parent / "web"       # project/web/
_UI_FILE = _WEB_DIR / "index.html"


def _load_ui(node) -> str:
    if not _UI_FILE.exists():
        raise FileNotFoundError(f"index.html not found at {_UI_FILE}")
    html = _UI_FILE.read_text(encoding="utf-8")
    config = (
        f"<script>"
        f"window.GALLERY_CONFIG={{wsPort:{node.ws_port},httpPort:{node.http_port}}};"
        f"</script>"
    )
    return html.replace("</head>", config + "\n</head>", 1)


# ── Image helpers ─────────────────────────────────────────────────────────────

def _ensure_rgb(path: Path) -> None:
    """Convert RGBA/palette PNGs to RGB so JPEG thumbnails work."""
    if path.suffix.lower() not in (".png", ".webp"):
        return
    try:
        from PIL import Image
        img = Image.open(path)
        if img.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", img.size, (255, 255, 255))
            if img.mode == "P":
                img = img.convert("RGBA")
            mask = img.split()[-1] if img.mode in ("RGBA", "LA") else None
            bg.paste(img, mask=mask)
            bg.save(path)
    except Exception as e:
        print(f"[IMG] RGBA conversion skipped ({path.name}): {e}")


# ── P2P push ──────────────────────────────────────────────────────────────────

def _push_to_peers(node, filename: str, file_path: Path) -> None:
    """Replicate a newly uploaded file to every known peer."""
    try:
        import requests as req
    except ImportError:
        print("[P2P] 'requests' not installed — run: pip install requests")
        return

    no_proxy = {"http": None, "https": None}

    for peer_id, peer in list(node.peers.items()):
        try:
            with open(file_path, "rb") as fh:
                resp = req.post(
                    f"http://{peer['ip']}:{peer['port']}/upload?from_peer=1",
                    files={"file": (filename, fh)},
                    timeout=20,
                    proxies=no_proxy,
                )
            print(f"[P2P] ✅ {filename} → {peer_id} ({peer['ip']}) [{resp.status_code}]")
        except Exception as e:
            print(f"[P2P] ❌ {filename} → {peer_id}: {e}")


# ── Flask app factory ─────────────────────────────────────────────────────────

def create_app(node):
    from src.assets.download_tracker import DownloadTracker
    tracker = DownloadTracker(node.share_dir / "gallery.db")

    app = Flask(__name__)

    print(f"[HTTP] Web dir   : {_WEB_DIR}")
    print(f"[HTTP] index.html: {'✅ found' if _UI_FILE.exists() else '❌ MISSING'}")

    # ── Static JS/CSS ──────────────────────────────────────────────────────

    @app.route("/js/<path:filename>")
    def serve_js(filename):
        path = _WEB_DIR / "js" / filename
        if not path.exists():
            return "Not found", 404
        return send_file(str(path), mimetype="application/javascript")

    # ── UI ─────────────────────────────────────────────────────────────────

    @app.route("/health")
    def health():
        return jsonify({
            "status": "ok",
            "wsPort": node.ws_port,
            "httpPort": node.http_port,
            "indexExists": _UI_FILE.exists(),
            "peers": list(node.peers.keys()),
        })

    @app.route("/")
    def index():
        try:
            return Response(_load_ui(node), mimetype="text/html")
        except FileNotFoundError as e:
            return f"<pre style='color:red;padding:2rem'>❌ {e}</pre>", 404
        except Exception as e:
            print(f"[HTTP] / error:\n{traceback.format_exc()}")
            return f"<pre style='color:red;padding:2rem'>❌ {e}</pre>", 500

    # ── File API ───────────────────────────────────────────────────────────

    @app.route("/api/files")
    def api_files():
        share_dir = node.share_dir
        files = []
        for f in share_dir.rglob("*"):
            if f.is_file() and "thumbs" not in f.parts and f.name != "gallery.db":
                rel = f.relative_to(share_dir)
                files.append({
                    "name":     f.name,
                    "path":     str(rel).replace("\\", "/"),
                    "size":     f.stat().st_size,
                    "category": rel.parts[0] if len(rel.parts) > 1 else "docs",
                    "mtime":    f.stat().st_mtime,
                })
        return jsonify(files)

    @app.route("/api/downloads")
    def api_downloads():
        """Return download counts for every file that has been downloaded."""
        try:
            return jsonify(tracker.status_for(
                [str(p.relative_to(node.share_dir)).replace("\\", "/")
                 for p in node.share_dir.rglob("*")
                 if p.is_file() and "thumbs" not in p.parts and p.name != "gallery.db"]
            ))
        except Exception as e:
            print(f"[HTTP] /api/downloads error: {e}")
            return jsonify({})

    @app.route("/api/peers")
    def api_peers():
        return jsonify(list(node.peers.values()))

    @app.route("/api/log")
    def api_log():
        import sqlite3
        db_path = node.share_dir / "gallery.db"
        if not db_path.exists():
            return jsonify([])
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT ts, ip, action, filepath FROM logs ORDER BY ts DESC LIMIT 200"
        ).fetchall()
        conn.close()
        return jsonify([dict(r) for r in rows])

    # ── Upload ─────────────────────────────────────────────────────────────

    @app.route("/upload", methods=["POST"])
    def upload():
        f = request.files.get("file")
        if not f or not f.filename:
            return jsonify({"ok": False, "error": "no file"}), 400

        filename  = os.path.basename(f.filename)
        category  = node.file_manager.categorize(filename)
        dest      = node.share_dir / category / filename
        dest.parent.mkdir(parents=True, exist_ok=True)
        f.save(str(dest))
        _ensure_rgb(dest)

        node.file_manager.make_thumb_async(dest)
        client_ip = request.remote_addr
        node.file_manager.log(client_ip, "upload", str(dest))
        node.notify_all({"event": "upload", "file": filename, "by": client_ip})

        is_from_peer = request.args.get("from_peer") == "1"
        if not is_from_peer:
            print(f"[P2P] Broadcasting '{filename}' to {len(node.peers)} peer(s)…")
            threading.Thread(
                target=_push_to_peers,
                args=(node, filename, dest),
                daemon=True,
            ).start()
        else:
            print(f"[P2P] Received '{filename}' from peer {client_ip}")

        return jsonify({"ok": True, "path": str(dest)})

    # ── Download ───────────────────────────────────────────────────────────

    @app.route("/download/<path:rel_path>")
    def download(rel_path):
        target = (node.share_dir / rel_path).resolve()
        if not str(target).startswith(str(node.share_dir.resolve())):
            return "Forbidden", 403
        if not target.exists():
            return "Not found", 404
        # Record download for tracking
        tracker.record(rel_path, request.remote_addr)
        node.file_manager.log(request.remote_addr, "download", str(target))
        return send_file(str(target), as_attachment=True, download_name=target.name)

    @app.route("/thumb/<path:rel_path>")
    def thumb(rel_path):
        p = node.share_dir / "thumbs" / rel_path
        if p.exists():
            return send_file(str(p), mimetype="image/jpeg")
        return "Not found", 404

    return app


def start_http(node):
    app = create_app(node)
    try:
        from waitress import serve
        print(f"[HTTP] Waitress serving on http://0.0.0.0:{node.http_port}")
        serve(app, host="0.0.0.0", port=node.http_port, threads=6)
    except ImportError:
        print("[HTTP] ⚠️  pip install waitress  (Flask dev server may fail on Python 3.12)")
        import logging
        logging.getLogger("werkzeug").setLevel(logging.WARNING)
        app.run(host="0.0.0.0", port=node.http_port, threaded=False, use_reloader=False)