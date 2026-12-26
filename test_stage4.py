"""Проверка этапа 4 с локальными сидами: python test_stage4.py"""
import asyncio
import tempfile
import unittest
from pathlib import Path

import bencode
import client
import torrent
from storage import Storage
from test_stage3 import DATA, HASHES, STEP, seeder


class Stage4(unittest.IsolatedAsyncioTestCase):
    async def test_download_with_bad_peer(self):
        files = [("d/a.bin", 100_000), ("d/sub/b.bin", 0), ("d/c.bin", 150_000)]
        meta = torrent.Torrent("d", bytes(20), STEP, HASHES, files, [])
        servers = [await asyncio.start_server(seeder(content), "127.0.0.1", 0)
                   for content in (bytes(len(DATA)), DATA)]     # первый врёт
        peers = [("127.0.0.1", s.sockets[0].getsockname()[1]) for s in servers]
        with tempfile.TemporaryDirectory() as tmp:
            ok = await client.download(meta, Storage(meta, tmp), b"L" * 20,
                                       lambda: peers, lambda _: None, rounds=1)
            result = b"".join(Path(tmp, name).read_bytes() for name, _ in files)
            Path(tmp, "d/a.bin").write_bytes(bytes(100_000))    # чужой файл
            with self.assertRaises(FileExistsError):
                Storage(meta, tmp)
        for server in servers:
            server.close()
        self.assertTrue(ok)
        self.assertEqual(result, DATA)

    def test_path_traversal(self):
        info = {b"name": b"d", b"piece length": 16384, b"pieces": bytes(20),
                b"files": [{b"length": 1, b"path": [b"..", b"evil"]}]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "bad.torrent")
            path.write_bytes(bencode.encode({b"info": info}))
            with self.assertRaises(ValueError):
                torrent.load(str(path))


if __name__ == "__main__":
    unittest.main()
