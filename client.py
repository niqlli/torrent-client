"""Торрент-клиент: скачивание всей раздачи у многих пиров.

Запуск: python client.py файл.torrent [папка] [--seed] [--port N] [--peer IP:ПОРТ]
"""
import argparse
import asyncio
import sys

import peer
import torrent
import tracker
from seeder import Seeder
from storage import Storage

CONNECTIONS = 30        # сколько пиров обслуживаем одновременно


class Download:
    def __init__(self, meta, storage, peer_id, log=print, on_piece=None):
        self.meta, self.storage, self.peer_id, self.log = meta, storage, peer_id, log
        self.on_piece = on_piece
        self.total = len(meta.piece_hashes)
        self.done = storage.have                # уже есть на диске
        self.pending = set(range(self.total)) - self.done   # ещё никто не качает
        self.active: set[int] = set()           # качаются прямо сейчас
        self.rarity = [0] * self.total          # у скольких пиров есть часть
        self.finished = asyncio.Event()

    def pick(self, available: set[int]):
        """Сначала редкие части (стратегия rarest first)."""
        choices = self.pending & available
        if not choices:
            return None
        index = min(choices, key=lambda i: (self.rarity[i], i))
        self.pending.remove(index)
        self.active.add(index)
        return index

    async def worker(self, addresses: asyncio.Queue):
        while not addresses.empty() and not self.finished.is_set():
            host, port = addresses.get_nowait()
            try:
                await self.session(host, port)
            except (OSError, TimeoutError, asyncio.IncompleteReadError,
                    peer.PeerError):
                pass                    # плохой пир: берём следующего

    async def session(self, host, port):
        link = await peer.Peer.connect(host, port, self.meta, self.peer_id)
        counted: set[int] = set()
        try:
            await link.send(peer.INTERESTED)
            async with asyncio.timeout(30):
                while link.choked or not link.have:
                    await link.receive()
            while not self.finished.is_set():
                for i in link.have - counted:
                    if 0 <= i < self.total:
                        self.rarity[i] += 1
                        counted.add(i)
                index = self.pick(link.have)
                if index is None:
                    if not (self.active & link.have):
                        return          # этот пир нам больше не нужен
                    await asyncio.sleep(0.5)    # вдруг часть вернётся в очередь
                    continue
                try:
                    async with asyncio.timeout(60):
                        data = await link.download_piece(self.meta, index)
                    self.storage.write(index, data)
                    self.done.add(index)
                    if self.on_piece:
                        self.on_piece(index)
                finally:                # не получилось: вернуть часть в очередь
                    self.active.discard(index)
                    if index not in self.done:
                        self.pending.add(index)
                self.log(f"Скачано {len(self.done)}/{self.total} "
                         f"({100 * len(self.done) / self.total:.1f}%) от {host}")
                if len(self.done) == self.total:
                    self.finished.set()
        finally:
            for i in counted:
                self.rarity[i] -= 1
            link.close()

    async def run(self, peers) -> bool:
        addresses = asyncio.Queue()
        for address in peers:
            addresses.put_nowait(address)
        workers = asyncio.gather(*(self.worker(addresses)
                                   for _ in range(min(CONNECTIONS, len(peers)))))
        finished = asyncio.create_task(self.finished.wait())
        await asyncio.wait({workers, finished}, return_when=asyncio.FIRST_COMPLETED)
        if workers.done():
            finished.cancel()
            workers.result()            # не прячем ошибки записи на диск
        else:
            workers.cancel()            # всё скачано, лишние соединения закрываем
        await asyncio.gather(workers, finished, return_exceptions=True)
        return len(self.done) == self.total


async def download(meta, storage, peer_id, find_peers, log=print, rounds=5,
                   on_piece=None):
    job = Download(meta, storage, peer_id, log, on_piece)
    if len(job.done) == job.total:
        storage.complete()
        return True
    for attempt in range(rounds):
        if attempt:
            log("Пиры закончились, снова спрашиваю трекеры...")
            await asyncio.sleep(10)
        peers = await asyncio.to_thread(find_peers)
        if peers and await job.run(peers):
            storage.complete()
            return True
    return False


async def session(args, meta, storage, peer_id, log=print):
    seeder = Seeder(meta, storage, peer_id, storage.have, log)
    try:
        await seeder.start(args.port)
    except OSError as error:
        log(f"Порт {args.port} недоступен, раздача выключена: {error}")

    def find_peers():
        if args.peer:                       # пиры заданы вручную
            return args.peer
        left = 0 if len(storage.have) == len(meta.piece_hashes) else None
        return tracker.get_peers(meta, peer_id, log, left=left)

    try:
        if not await download(meta, storage, peer_id, find_peers, log,
                              on_piece=seeder.announce_piece):
            raise peer.PeerError("Не удалось скачать все части. Запустите ещё раз, чтобы докачать")
        log(f"Готово: {args.folder}")
        if args.seed and seeder.server:
            log(f"Раздаю на порту {args.port}")
            minutes = 0
            while True:
                if minutes % 30 == 0 and not args.peer:   # напоминаем трекерам о себе
                    await asyncio.to_thread(find_peers)
                await asyncio.sleep(60)
                minutes += 1
                log(f"Отдано {seeder.uploaded / 2**20:.1f} МиБ, "
                      f"подключено пиров: {len(seeder.links)}")
    finally:
        await seeder.close()


def address(text: str):
    host, separator, port = text.rpartition(":")
    if not separator or not host or not port.isdigit():
        raise argparse.ArgumentTypeError("нужен формат IP:ПОРТ")
    return host, int(port)


def main() -> None:
    parser = argparse.ArgumentParser(description="Учебный торрент-клиент")
    parser.add_argument("torrent")
    parser.add_argument("folder", nargs="?", default="downloads")
    parser.add_argument("--seed", action="store_true", help="раздавать после загрузки")
    parser.add_argument("--port", type=int, default=tracker.PORT)
    parser.add_argument("--peer", type=address, action="append",
                        help="адрес пира вручную, без трекера")
    args = parser.parse_args()
    tracker.PORT = args.port                # этот порт сообщаем трекеру
    try:
        meta = torrent.load(args.torrent)
        print("Проверяю файлы на диске...")
        storage = Storage(meta, args.folder)
    except (OSError, ValueError, KeyError, TypeError) as error:
        sys.exit(f"Ошибка: {error}")
    print(f"Уже есть частей: {len(storage.have)}/{len(meta.piece_hashes)}")
    try:
        asyncio.run(session(args, meta, storage, tracker.make_peer_id()))
    except peer.PeerError as error:
        sys.exit(str(error))
    except KeyboardInterrupt:
        print("\nОстановлено")


if __name__ == "__main__":
    main()
