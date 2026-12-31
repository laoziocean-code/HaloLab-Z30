# SPDX-License-Identifier: LicenseRef-Wonder-Lantern-Community-2.0 AND MIT
# Copyright (c) 2026 HaloLab Z30 contributors
"""PC-side probe for HaloLab Z30 5 GHz STA service (UDP 15742 beacon + TCP 15741 commands)."""
import argparse
import json
import socket
import struct
import sys

HL_REQ_MAGIC = 0x31534C48
HL_RESP_MAGIC = 0x31524C48
HL_BEACON_MAGIC = 0x335A4C48
HL_TCP_PORT = 15741
HL_UDP_PORT = 15742


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError('connection closed by camera')
        buf.extend(chunk)
    return bytes(buf)


def request(sock: socket.socket, cmd: int, p0: int = 0, p1: int = 0, payload: bytes = b''):
    sock.sendall(struct.pack('<IHHIII', HL_REQ_MAGIC, cmd, 0, p0, p1, len(payload)) + payload)
    magic, status, flags, aux, plen = struct.unpack('<IHHII', _recv_exact(sock, 16))
    if magic != HL_RESP_MAGIC:
        raise RuntimeError(f'bad response magic {magic:#x}')
    data = _recv_exact(sock, plen) if plen else b''
    return status, flags, aux, data


def listen_beacon(timeout: float) -> int:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(('', HL_UDP_PORT))
    sock.settimeout(timeout)
    print(f'Listening for HLZ3 beacon on UDP :{HL_UDP_PORT} (timeout {timeout:.1f}s)...')
    try:
        raw, addr = sock.recvfrom(256)
    except socket.timeout:
        print('No beacon received.')
        return 1
    if len(raw) < 64:
        print(f'Short packet ({len(raw)} B) from {addr}')
        return 1
    magic, ver, busy, port, ip_b, rid = struct.unpack_from('<IBBH4sI', raw, 0)
    if magic != HL_BEACON_MAGIC:
        print(f'Unexpected magic {magic:#x} from {addr}')
        return 1
    ip = '.'.join(str(b) for b in ip_b)
    ssid = raw[16:40].split(b'\x00', 1)[0].decode('utf-8', 'replace')
    tag = raw[40:64].split(b'\x00', 1)[0].decode('ascii', 'replace')
    print(json.dumps({
        'from': addr[0],
        'version': ver,
        'busy': bool(busy),
        'tcp_port': port,
        'ip': ip,
        'resident_id': f'0x{rid:08x}',
        'ssid': ssid,
        'tag': tag,
    }, ensure_ascii=False, indent=2))
    return 0


def probe_host(host: str, port: int, list_photos: bool, shutdown: bool) -> int:
    with socket.create_connection((host, port), timeout=5.0) as sock:
        status, _, aux, data = request(sock, 0x01)
        print(f'PING status={status} resident_id=0x{aux:08x} payload={data.decode("utf-8", "replace")}')
        if list_photos:
            status, _, next_cursor, data = request(sock, 0x02, 0, 20)
            pos = 0
            items = []
            while pos + 12 <= len(data):
                pid, sz, kind, plen = struct.unpack_from('<IIBB', data, pos)
                pos += 12
                path = data[pos:pos + plen].decode('ascii', 'replace')
                pos += plen
                items.append({'id': f'0x{pid:08x}', 'size': sz, 'kind': kind, 'path': path})
            print(f'LIST_PHOTOS status={status} next=0x{next_cursor:08x} count={len(items)}')
            for item in items:
                print(' ', item)
        if shutdown:
            status, _, _, _ = request(sock, 0x0C)
            print(f'SHUTDOWN_STA status={status}')
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--listen-beacon', action='store_true')
    ap.add_argument('--timeout', type=float, default=10.0)
    ap.add_argument('--host', help='camera IP address')
    ap.add_argument('--port', type=int, default=HL_TCP_PORT)
    ap.add_argument('--list', action='store_true', help='list recent photos')
    ap.add_argument('--shutdown', action='store_true', help='send SHUTDOWN_STA')
    args = ap.parse_args()
    if args.listen_beacon:
        return listen_beacon(args.timeout)
    if args.host:
        return probe_host(args.host, args.port, args.list, args.shutdown)
    ap.print_help()
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
