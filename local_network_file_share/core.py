import socket
import json
import threading
import time

BROADCAST_PORT = 9999
BROADCAST_INTERVAL = 5
PEER_TIMEOUT = 15


class UDPDiscovery:
    def __init__(self, node):
        self.node = node
        self.broadcast_addrs = self._get_all_broadcast_addrs()
        best = self._best_lan_ip()
        if best and best != self.node.ip:
            print(f"[UDP] corrected node.ip: {self.node.ip} -> {best}")
            self.node.ip = best

    @staticmethod
    def _is_virtual(ip):
        return (
            ip.startswith("198.18.")
            or ip.startswith("198.19.")
            or ip.startswith("169.254.")
            or ip.startswith("127.")
        )

    @staticmethod
    def _lan_priority(ip):
        if ip.startswith("192.168."):
            return 0
        if ip.startswith("10."):
            return 1
        if ip.startswith("172."):
            return 2
        return 9

    def _all_lan_ips(self):
        seen = set()
        result = []
        probes = [
            "192.168.71.1",
            "192.168.1.1",
            "192.168.0.1",
            "10.0.0.1",
            "172.16.0.1",
            "8.8.8.8",
        ]
        for target in probes:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.settimeout(1)
                s.connect((target, 80))
                ip = s.getsockname()[0]
                s.close()
                if ip not in seen:
                    seen.add(ip)
                    result.append(ip)
            except Exception:
                pass
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                ip = info[4][0]
                if ip not in seen:
                    seen.add(ip)
                    result.append(ip)
        except Exception:
            pass
        return result

    def _best_lan_ip(self):
        candidates = [ip for ip in self._all_lan_ips() if not self._is_virtual(ip)]
        if not candidates:
            return None
        candidates.sort(key=self._lan_priority)
        return candidates[0]

    def _get_all_broadcast_addrs(self):
        addrs = []
        for ip in self._all_lan_ips():
            if self._is_virtual(ip):
                continue
            parts = ip.split(".")
            bc = "{}.{}.{}.255".format(parts[0], parts[1], parts[2])
            if bc not in addrs:
                addrs.append(bc)
        return addrs if addrs else ["255.255.255.255"]

    def run(self):
        threading.Thread(target=self._broadcast, daemon=True).start()
        self._listen()

    def _broadcast(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        print(
            "[UDP] broadcast -> {}:{}".format(
                ", ".join(self.broadcast_addrs), BROADCAST_PORT
            )
        )
        while True:
            payload = json.dumps(
                {
                    "node_id": self.node.node_id,
                    "ip": self.node.ip,
                    "port": self.node.http_port,
                    "ws_port": self.node.ws_port,
                }
            ).encode()
            for bc in self.broadcast_addrs:
                try:
                    sock.sendto(payload, (bc, BROADCAST_PORT))
                except Exception as e:
                    print("[UDP] broadcast error ({}): {}".format(bc, e))
            now = time.time()
            self.node.peers = {
                k: v
                for k, v in self.node.peers.items()
                if now - v["last_seen"] < PEER_TIMEOUT
            }
            time.sleep(BROADCAST_INTERVAL)

    def _listen(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("0.0.0.0", BROADCAST_PORT))
        print("[UDP] listening on port {}".format(BROADCAST_PORT))
        while True:
            try:
                data, addr = sock.recvfrom(1024)
                info = json.loads(data)
                if info["node_id"] != self.node.node_id:
                    info["last_seen"] = time.time()
                    self.node.peers[info["node_id"]] = info
                    print("[UDP] found peer: {} ({})".format(info["node_id"], addr[0]))
            except Exception:
                pass