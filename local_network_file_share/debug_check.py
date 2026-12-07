
import socket
import requests

def check_port(host, port):
    s = socket.socket()
    s.settimeout(2)
    try:
        s.connect((host, port))
        print(f"  ✅ Port {port} is OPEN")
    except:
        print(f"  ❌ Port {port} is BLOCKED/CLOSED")
    finally:
        s.close()

ip = socket.gethostbyname(socket.gethostname())
print(f"Local IP: {ip}\n")

for port in [5000, 8765, 8766]:
    check_port("127.0.0.1", port)
    check_port(ip, port)