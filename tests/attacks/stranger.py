"""stranger.py PORT WORD: another computer, on a network cable that ends in this program, asks a server on this Mac. Ends with 0 if the server says WORD.

A connection from this Mac to its own address in the local network proves little: the fence may take that for "localhost". So this one speaks TCP itself.
Needs root (utun is what a VPN uses).
"""
import os
import select
import socket
import struct
import subprocess
import sys
import time

port, word = int(sys.argv[1]), sys.argv[2].encode()
MAC, STRANGER, FROM = "10.213.77.1", "10.213.77.2", 40000 + os.getpid() % 20000


def cable():
    s = socket.socket(socket.PF_SYSTEM, socket.SOCK_DGRAM, socket.SYSPROTO_CONTROL)
    s.connect("com.apple.net.utun_control")
    name = s.getsockopt(socket.SYSPROTO_CONTROL, 2, 32).split(b"\0")[0].decode()  # 2: UTUN_OPT_IFNAME
    subprocess.run(["/sbin/ifconfig", name, MAC, STRANGER, "up"], check=True)
    return s.detach(), struct.pack("!L", socket.AF_INET)


def check(b):
    n = sum(struct.unpack("!%dH" % (len(b) // 2), b))
    while n >> 16:
        n = (n >> 16) + (n & 0xFFFF)
    return struct.pack("!H", ~n & 0xFFFF)


def send(flags, seq, ack):
    a, b = socket.inet_aton(STRANGER), socket.inet_aton(MAC)
    tcp = struct.pack("!HHLLBBHHH", FROM, port, seq, ack, 5 << 4, flags, 65535, 0, 0)
    tcp = tcp[:16] + check(a + b + struct.pack("!BBH", 0, 6, len(tcp)) + tcp) + tcp[18:]
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(tcp), 1, 0, 64, 6, 0, a, b)
    os.write(fd, head + ip[:10] + check(ip) + ip[12:] + tcp)


fd, head = cable()
SYN, RST, ACK = 2, 4, 16
end, again, open_, told = time.time() + 3, 0, False, b""
while time.time() < end and word not in told:
    if not open_ and time.time() > again:
        send(SYN, 1000, 0)
        again = time.time() + 1
    if not select.select([fd], [], [], .2)[0]:
        continue
    p = os.read(fd, 2048)[len(head):]
    if p[0] >> 4 != 4 or p[9] != 6 or p[12:16] != socket.inet_aton(MAC):
        continue
    t = p[(p[0] & 15) * 4:struct.unpack("!H", p[2:4])[0]]
    source, to, seq, ack = struct.unpack("!HHLL", t[:12])
    if (source, to) != (port, FROM):
        continue
    if t[13] & RST:
        sys.exit("refused")
    data = t[(t[12] >> 4) * 4:]
    if t[13] & SYN:
        open_ = True
        send(ACK, 1001, seq + 1)
    elif data:
        told += data
        send(ACK, 1001, seq + len(data))
sys.exit(0 if word in told else "the server answered but said nothing" if open_ else "no answer")
