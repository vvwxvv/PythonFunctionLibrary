# run_ifcheck.py  — paste and run with: python run_ifcheck.py
import socket

print("All interfaces on this machine:")
try:
    for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
        ip = info[4][0]
        print(f"  {ip}")
except Exception as e:
    print(f"  getaddrinfo failed: {e}")

# Also try the routing method
import socket as s
interfaces = []
for target in ["8.8.8.8", "192.168.1.1", "192.168.71.1", "10.0.0.1"]:
    try:
        sock = s.socket(s.AF_INET, s.SOCK_DGRAM)
        sock.connect((target, 80))
        ip = sock.getsockname()[0]
        sock.close()
        interfaces.append((target, ip))
        print(f"  Route to {target} → uses {ip}")
    except:
        pass