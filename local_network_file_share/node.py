import socket
import threading
import time
from pathlib import Path


class GalleryNode:
    """Each running instance is an equal P2P node."""

    def __init__(self, share_dir="./shared", http_port=8765, ws_port=8766):
        self.node_id   = socket.gethostname()
        self.ip        = self._get_local_ip()
        self.http_port = http_port
        self.ws_port   = ws_port
        self.share_dir = Path(share_dir)
        self.peers: dict[str, dict] = {}  # {node_id: {ip, port, last_seen}}
        self.ws_clients: set = set()      # connected WebSocket clients
        self.ws_loop   = None             # set by ws_notify at startup
        self._ensure_dirs()

    # ── IP detection ──────────────────────────────────────────────────────────

    def _get_local_ip(self) -> str:
        import ipaddress

        def _is_real_lan(ip_str: str) -> bool:
            try:
                ip = ipaddress.ip_address(ip_str)
                if not ip.is_private:
                    return False
                if ip_str.startswith(("198.18.", "198.19.")):
                    return False          # Hyper-V / VMware benchmark range
                if ip.is_loopback or ip.is_link_local:
                    return False
                return True
            except Exception:
                return False

        def _lan_priority(ip_str: str) -> int:
            if ip_str.startswith("192.168."): return 0
            if ip_str.startswith("10."):      return 1
            if ip_str.startswith("172."):     return 2  # includes WSL2
            return 9

        gateway_probes = [
            "192.168.71.1", "192.168.1.1", "192.168.0.1",
            "10.0.0.1", "172.16.0.1", "8.8.8.8",
        ]
        candidates: list[str] = []
        seen: set[str] = set()

        for target in gateway_probes:
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.settimeout(1)
                    s.connect((target, 80))
                    ip = s.getsockname()[0]
                    if ip not in seen and _is_real_lan(ip):
                        seen.add(ip)
                        candidates.append(ip)
            except Exception:
                pass

        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ip = info[4][0]
                if ip not in seen and _is_real_lan(ip):
                    seen.add(ip)
                    candidates.append(ip)
        except Exception:
            pass

        if candidates:
            candidates.sort(key=_lan_priority)
            chosen = candidates[0]
            skipped = [i for i in candidates if i != chosen]
            if skipped:
                print(f"[IP] Skipped virtual adapters: {skipped}")
            print(f"[IP] ✅ Using {chosen}")
            return chosen

        # Fallback
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("8.8.8.8", 80))
                fb = s.getsockname()[0]
            print(f"[IP] ⚠️  Fallback: {fb}")
            return fb
        except Exception:
            return "127.0.0.1"

    # ── Dirs ──────────────────────────────────────────────────────────────────

    def _ensure_dirs(self):
        for folder in ["images", "designs", "docs", "thumbs"]:
            (self.share_dir / folder).mkdir(parents=True, exist_ok=True)

    # ── WebSocket broadcast ───────────────────────────────────────────────────

    def notify_all(self, message: dict):
        """Push a JSON message to every connected browser."""
        import json
        import asyncio

        if not self.ws_clients:
            return

        msg_json = json.dumps(message)
        loop = self.ws_loop
        dead: set = set()

        for client in self.ws_clients:
            try:
                if loop and loop.is_running():
                    asyncio.run_coroutine_threadsafe(client.send(msg_json), loop)
            except Exception as e:
                print(f"[WS] send failed: {e}")
                dead.add(client)

        self.ws_clients -= dead

    # ── Start ─────────────────────────────────────────────────────────────────

    def start(self):
        """Start all subsystems concurrently in daemon threads."""
        from src.assets.udp_discovery import UDPDiscovery
        from src.assets.http_server   import start_http
        from src.assets.ws_notify     import start_ws
        from src.assets.file_manager  import FileManager

        self.file_manager = FileManager(self.share_dir)

        threads = [
            threading.Thread(target=UDPDiscovery(self).run,        daemon=True),
            threading.Thread(target=start_http, args=(self,),       daemon=True),
            threading.Thread(target=start_ws,   args=(self,),       daemon=True),
            threading.Thread(target=self.file_manager.cleanup_loop, daemon=True),
        ]
        for t in threads:
            t.start()

        print(f"[★] 节点启动: http://{self.ip}:{self.http_port}")
        print(f"[★] WebSocket:  ws://{self.ip}:{self.ws_port}")

        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            print("\n[节点关闭]")