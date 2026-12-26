"""Проверка этапа 3 с локальным учебным сидом: python test_stage3.py"""
import asyncio
import hashlib
import struct
import unittest

import peer
import torrent

DATA = bytes(i % 251 for i in range(250_000))
STEP = 131072
HASHES = [hashlib.sha1(DATA[i:i + STEP]).digest() for i in range(0, len(DATA), STEP)]
META = torrent.Torrent("t", bytes(20), STEP, HASHES, [("t", len(DATA))], [])


def seeder(content):
    async def handle(reader, writer):
        hello = await reader.readexactly(68)
        writer.write(hello[:48] + b"S" * 20)
        writer.write(struct.pack(">IBB", 2, peer.BITFIELD, 0b11000000))
        writer.write(struct.pack(">IB", 1, peer.UNCHOKE))
        try:
            while True:
                length = int.from_bytes(await reader.readexactly(4), "big")
                message = await reader.readexactly(length)
                if message[0] == peer.REQUEST:
                    index, begin, size = struct.unpack(">III", message[1:])
                    start = index * STEP + begin
                    block = content[start:start + size]
                    writer.write(struct.pack(">IBII", 9 + len(block), peer.PIECE,
                                             index, begin) + block)
        except (asyncio.IncompleteReadError, ConnectionError):
            writer.close()
    return handle


class Stage3(unittest.IsolatedAsyncioTestCase):
    async def fetch(self, content, index):
        server = await asyncio.start_server(seeder(content), "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        async with server:
            return await peer.fetch_piece(META, [("127.0.0.1", port)], b"L" * 20,
                                          index, log=lambda _: None)

    async def test_full_and_last_piece(self):
        self.assertEqual(await self.fetch(DATA, 0), DATA[:STEP])
        self.assertEqual(await self.fetch(DATA, 1), DATA[STEP:])

    async def test_corrupted_data_rejected(self):
        with self.assertRaises(peer.PeerError):
            await self.fetch(bytes(len(DATA)), 0)


if __name__ == "__main__":
    unittest.main()
