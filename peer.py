"""Peer Wire Protocol (BEP 3): рукопожатие и скачивание части у пира.

Запуск: python peer.py файл.torrent [номер_части]
"""
import asyncio
import hashlib
import struct
import sys
from pathlib import Path

import torrent
import tracker

PROTOCOL = b"\x13BitTorrent protocol"   # длина (19) и название протокола
BLOCK = 16 * 1024
PIPELINE = 5                            # сколько запросов держим «в пути»
MAX_MESSAGE = 1 << 20                   # защита от огромных сообщений

CHOKE, UNCHOKE, INTERESTED, NOT_INTERESTED, HAVE, BITFIELD, REQUEST, PIECE = range(8)


class PeerError(Exception):
    pass


def piece_size(meta: torrent.Torrent, index: int) -> int:
    """Все части одинаковые, кроме последней: она обычно короче."""
    return min(meta.piece_length, meta.total_length - index * meta.piece_length)


class Peer:
    def __init__(self, reader, writer, piece_count: int):
        self.reader, self.writer = reader, writer
        self.piece_count = piece_count
        self.have: set[int] = set()     # какие части есть у пира
        self.choked = True              # изначально пир нам ничего не отдаёт

    @classmethod
    async def connect(cls, host, port, meta, peer_id, timeout=5):
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port), timeout)
        try:
            writer.write(PROTOCOL + bytes(8) + meta.info_hash + peer_id)
            await writer.drain()
            reply = await asyncio.wait_for(reader.readexactly(68), timeout)
            if reply[:20] != PROTOCOL:
                raise PeerError("это не BitTorrent-пир")
            if reply[28:48] != meta.info_hash:
                raise PeerError("пир раздаёт другой торрент")
        except BaseException:
            writer.close()
            raise
        return cls(reader, writer, len(meta.piece_hashes))

    async def send(self, message_id: int, payload: bytes = b""):
        self.writer.write(struct.pack(">IB", len(payload) + 1, message_id) + payload)
        await self.writer.drain()

    async def receive(self, timeout=15):
        """Прочитать одно сообщение и обновить состояние пира."""
        async def read():
            (length,) = struct.unpack(">I", await self.reader.readexactly(4))
            if length > MAX_MESSAGE:
                raise PeerError("слишком длинное сообщение")
            return await self.reader.readexactly(length)

        data = await asyncio.wait_for(read(), timeout)
        if not data:                    # keep-alive
            return None, b""
        message_id, payload = data[0], data[1:]
        if message_id == CHOKE:
            self.choked = True
        elif message_id == UNCHOKE:
            self.choked = False
        elif message_id == HAVE and len(payload) == 4:
            self.have.add(int.from_bytes(payload, "big"))
        elif message_id == BITFIELD:    # по биту на часть, старший бит первым
            self.have.update(
                i for i in range(min(self.piece_count, len(payload) * 8))
                if payload[i // 8] & (0x80 >> (i % 8)))
        return message_id, payload

    async def download_piece(self, meta: torrent.Torrent, index: int) -> bytes:
        size = piece_size(meta, index)
        await self.send(INTERESTED)
        # ждём, пока пир сообщит о наличии части и разрешит качать
        async with asyncio.timeout(30):
            while self.choked or index not in self.have:
                await self.receive()

        offsets = list(range(0, size, BLOCK))
        waiting: dict[int, int] = {}    # смещение -> длина запрошенного блока
        data = bytearray(size)
        while offsets or waiting:
            while offsets and len(waiting) < PIPELINE:
                begin = offsets.pop(0)
                waiting[begin] = min(BLOCK, size - begin)
                await self.send(REQUEST, struct.pack(">III", index, begin, waiting[begin]))
            message_id, payload = await self.receive()
            if message_id == CHOKE:
                raise PeerError("пир прекратил отдачу")
            if message_id != PIECE or len(payload) < 8:
                continue
            got_index, begin = struct.unpack_from(">II", payload)
            block = payload[8:]
            if got_index != index or waiting.get(begin) != len(block):
                continue                # не то, что мы просили
            data[begin:begin + len(block)] = block
            del waiting[begin]

        if hashlib.sha1(data).digest() != meta.piece_hashes[index]:
            raise PeerError("SHA-1 не совпал: данные повреждены")
        return bytes(data)

    def close(self):
        self.writer.close()


async def fetch_piece(meta, peers, peer_id, index, log=print):
    """Перебирать пиров, пока один из них не отдаст часть."""
    for host, port in peers:
        peer = None
        try:
            peer = await Peer.connect(host, port, meta, peer_id)
            data = await peer.download_piece(meta, index)
            log(f"  {host}:{port}: часть получена")
            return data
        except (OSError, TimeoutError, asyncio.IncompleteReadError, PeerError) as error:
            log(f"  {host}:{port}: {error or type(error).__name__}")
        finally:
            if peer:
                peer.close()
    raise PeerError("ни один пир не отдал часть")


def main() -> None:
    if len(sys.argv) not in (2, 3):
        sys.exit("Использование: python peer.py файл.torrent [номер_части]")
    meta = torrent.load(sys.argv[1])
    index = int(sys.argv[2]) if len(sys.argv) == 3 else 0
    if not 0 <= index < len(meta.piece_hashes):
        sys.exit("Нет части с таким номером")
    peer_id = tracker.make_peer_id()
    print("Опрашиваю трекеры:")
    peers = tracker.get_peers(meta, peer_id)
    print(f"Скачиваю часть {index}:")
    try:
        data = asyncio.run(fetch_piece(meta, peers, peer_id, index))
    except PeerError as error:
        sys.exit(str(error))
    Path(f"piece_{index}.bin").write_bytes(data)
    print(f"SHA-1 совпал, {len(data)} байт сохранено в piece_{index}.bin")


if __name__ == "__main__":
    main()
