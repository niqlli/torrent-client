"""Проверка этапа 2 на локальных учебных трекерах: python test_stage2.py"""
import socket
import struct
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

import bencode
import torrent
import tracker

PEER = bytes([127, 0, 0, 1]) + struct.pack(">H", 51413)
HASH = bytes(range(20))             # включает нулевой байт и пробельные символы
seen = {}


class FakeHTTP(BaseHTTPRequestHandler):
    def do_GET(self):
        seen.update(parse_qs(urlsplit(self.path).query, encoding="latin-1"))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(bencode.encode({b"interval": 60, b"peers": PEER}))

    def log_message(self, *args):
        pass


def fake_udp(sock):
    data, addr = sock.recvfrom(2048)
    _, _, tid = struct.unpack(">QII", data)
    sock.sendto(struct.pack(">IIQ", 0, tid, 777), addr)
    data, addr = sock.recvfrom(2048)
    conn, _, tid, info_hash = struct.unpack_from(">QII20s", data)
    assert (len(data), conn, info_hash) == (98, 777, HASH)
    sock.sendto(struct.pack(">IIIII", 1, tid, 60, 0, 1) + PEER, addr)


class Stage2(unittest.TestCase):
    def test_both_protocols(self):
        server = HTTPServer(("127.0.0.1", 0), FakeHTTP)
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp.bind(("127.0.0.1", 0))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        threading.Thread(target=fake_udp, args=(udp,), daemon=True).start()
        meta = torrent.Torrent("t", HASH, 16384, [bytes(20)], [("t", 100)], [
            f"http://127.0.0.1:{server.server_port}/announce",
            f"udp://127.0.0.1:{udp.getsockname()[1]}/announce",
            "file:///etc/passwd",
        ])
        log = []
        try:
            peers = tracker.get_peers(meta, tracker.make_peer_id(), log.append)
        finally:
            server.shutdown()
            server.server_close()
            udp.close()
        self.assertEqual(peers, [("127.0.0.1", 51413)])
        self.assertEqual(seen["info_hash"][0].encode("latin-1"), HASH)
        self.assertIn("неподдерживаемый", log[-1])


if __name__ == "__main__":
    unittest.main()
