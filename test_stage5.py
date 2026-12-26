"""Проверка этапа 5: раздача и докачка. Запуск: python test_stage5.py"""
import asyncio
import os
import tempfile
import unittest
from pathlib import Path

import client
import create
import peer
import torrent
from seeder import Seeder
from storage import Storage


class Stage5(unittest.IsolatedAsyncioTestCase):
    async def test_seed_and_resume(self):
        data = os.urandom(700_000)
        old = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                Path("src").mkdir()
                Path("src/demo.bin").write_bytes(data)
                meta = torrent.load(str(create.create("src/demo.bin")))
                source = Storage(meta, "src")
                seed = Seeder(meta, source, b"S" * 20, source.have)
                port = await seed.start(0, "127.0.0.1")

                # прерванная загрузка: есть метка и только первая часть
                first = Storage(meta, "out")
                first.write(0, data[:meta.piece_length])
                resumed = Storage(meta, "out")
                self.assertEqual(resumed.have, {0})

                ok = await client.download(
                    meta, resumed, b"L" * 20, lambda: [("127.0.0.1", port)],
                    lambda _: None, rounds=1)
                self.assertTrue(ok)
                self.assertEqual(Path("out/demo.bin").read_bytes(), data)
                self.assertFalse(resumed.marker.exists())
                self.assertEqual(seed.uploaded, len(data) - meta.piece_length)

                with self.assertRaises(peer.PeerError):     # запрос за границей части
                    seed.upload(None, 0, meta.piece_length, peer.BLOCK)
                await seed.close()
            finally:
                os.chdir(old)


if __name__ == "__main__":
    unittest.main()
