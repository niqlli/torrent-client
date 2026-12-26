"""Раздача: принимаем входящие соединения и отдаём блоки."""
import asyncio
import struct

import peer

MAX_PEERS = 30


class Seeder:
    def __init__(self, meta, storage, peer_id, have: set[int], log=print):
        self.meta, self.storage, self.peer_id, self.log = meta, storage, peer_id, log
        self.have = have                # общее множество с загрузчиком
        self.links: set[peer.Peer] = set()
        self.uploaded = 0
        self.server = None

    async def start(self, port: int, host="0.0.0.0") -> int:
        self.server = await asyncio.start_server(self.handle, host, port)
        return self.server.sockets[0].getsockname()[1]

    def _message(self, link, message_id, payload=b""):
        link.writer.write(struct.pack(">IB", len(payload) + 1, message_id) + payload)

    def announce_piece(self, index: int):
        for link in self.links:
            self._message(link, peer.HAVE, struct.pack(">I", index))

    def bitfield(self) -> bytes:
        bits = bytearray((len(self.meta.piece_hashes) + 7) // 8)
        for i in self.have:
            bits[i // 8] |= 0x80 >> (i % 8)
        return bytes(bits)

    async def handle(self, reader, writer):
        link = peer.Peer(reader, writer, len(self.meta.piece_hashes))
        try:
            hello = await asyncio.wait_for(reader.readexactly(68), 10)
            if (hello[:20] != peer.PROTOCOL or hello[28:48] != self.meta.info_hash
                    or hello[48:] == self.peer_id or len(self.links) >= MAX_PEERS):
                return
            writer.write(peer.PROTOCOL + bytes(8) + self.meta.info_hash + self.peer_id)
            self._message(link, peer.BITFIELD, self.bitfield())
            self.links.add(link)
            unchoked = False
            while True:
                message_id, payload = await link.receive(timeout=180)
                if message_id == peer.INTERESTED:
                    self._message(link, peer.UNCHOKE)
                    unchoked = True
                elif message_id == peer.REQUEST and unchoked and len(payload) == 12:
                    self.upload(link, *struct.unpack(">III", payload))
                await writer.drain()
        except (OSError, TimeoutError, asyncio.IncompleteReadError,
                peer.PeerError):
            pass
        finally:
            self.links.discard(link)
            writer.close()

    def upload(self, link, index, begin, length):
        # запрос пришёл из сети: проверяем все числа до чтения с диска
        if (index not in self.have or not 0 < length <= peer.BLOCK
                or begin + length > peer.piece_size(self.meta, index)):
            raise peer.PeerError("недопустимый запрос")
        block = self.storage.read(index, begin, length)
        self._message(link, peer.PIECE, struct.pack(">II", index, begin) + block)
        self.uploaded += len(block)

    async def close(self):
        if self.server:
            self.server.close()
            for link in list(self.links):
                link.close()
            await self.server.wait_closed()
