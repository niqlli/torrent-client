"""Проверка этапа 1. Запуск: python test_stage1.py"""
import hashlib
import tempfile
import unittest
from pathlib import Path

import bencode
import torrent


class Stage1(unittest.TestCase):
    def test_roundtrip(self):
        raw = b"d3:bar4:spam3:fooli42ei-3ei0eee"
        self.assertEqual(bencode.encode(bencode.decode(raw)), raw)

    def test_bad_input(self):
        for raw in (b"i03e", b"i-0e", b"5:ab", b"li1e", b"d1:a", b"i1ei2e", b"x"):
            with self.assertRaises(bencode.BencodeError, msg=raw):
                bencode.decode(raw)

    def test_load(self):
        data = b"a" * 40000
        info = {b"name": b"demo.bin", b"length": len(data), b"piece length": 16384,
                b"pieces": b"".join(hashlib.sha1(data[i:i + 16384]).digest()
                                    for i in range(0, len(data), 16384))}
        meta = {b"announce": b"http://tracker.example/announce", b"info": info}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "demo.torrent")
            path.write_bytes(bencode.encode(meta))
            t = torrent.load(str(path))
        self.assertEqual((t.total_length, len(t.piece_hashes)), (40000, 3))
        self.assertEqual(t.info_hash, hashlib.sha1(bencode.encode(info)).digest())


if __name__ == "__main__":
    unittest.main()
