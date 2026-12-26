"""Получение списка пиров от трекера (BEP 3, 15, 23).

Запуск: python tracker.py файл.torrent
"""
import http.client
import ipaddress
import secrets
import socket
import struct
import sys
import urllib.parse
import urllib.request

import bencode
import torrent

PORT = 6881                     # порт, на котором клиент будет принимать пиров
UDP_MAGIC = 0x41727101980       # постоянная из BEP 15
MAX_RESPONSE = 1 << 20          # не читаем от трекера больше 1 МиБ


class TrackerError(Exception):
    pass


def make_peer_id() -> bytes:
    return b"-PY0001-" + secrets.token_bytes(12)


def parse_compact(raw: bytes) -> list[tuple[str, int]]:
    """Компактный формат: 4 байта IPv4 и 2 байта порта на каждого пира."""
    if len(raw) % 6:
        raise TrackerError("повреждённый список пиров")
    peers = []
    for ip, port in struct.iter_unpack(">4sH", raw):
        if port:
            peers.append((str(ipaddress.IPv4Address(ip)), port))
    return peers


def announce_http(url, info_hash, peer_id, left, timeout=10):
    query = urllib.parse.urlencode({
        "info_hash": info_hash, "peer_id": peer_id, "port": PORT,
        "uploaded": 0, "downloaded": 0, "left": left,
        "compact": 1, "event": "started",
    }, quote_via=urllib.parse.quote)
    full = url + ("&" if "?" in url else "?") + query
    request = urllib.request.Request(full, headers={"User-Agent": "PyTorrent/0.1"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        body = response.read(MAX_RESPONSE)

    reply = bencode.decode(body)
    if b"failure reason" in reply:
        raise TrackerError(reply[b"failure reason"].decode(errors="replace"))
    peers = reply.get(b"peers", b"")
    if isinstance(peers, bytes):
        return parse_compact(peers)
    return [(p[b"ip"].decode(), p[b"port"]) for p in peers]   # старый формат


def _exchange(sock, packet, action, tid, min_size, attempts=3):
    """Отправить UDP-пакет и дождаться ответа. UDP может терять пакеты."""
    for _ in range(attempts):
        sock.send(packet)
        try:
            reply = sock.recv(65535)
        except TimeoutError:
            continue
        if len(reply) < 8:
            continue
        got_action, got_tid = struct.unpack_from(">II", reply)
        if got_tid != tid:
            continue
        if got_action == 3:                     # трекер сообщил об ошибке
            raise TrackerError(reply[8:].decode(errors="replace"))
        if got_action == action and len(reply) >= min_size:
            return reply
    raise TrackerError("трекер не отвечает")


def announce_udp(url, info_hash, peer_id, left, timeout=5):
    parsed = urllib.parse.urlsplit(url)
    if not parsed.hostname or not parsed.port:
        raise TrackerError("в адресе нет хоста или порта")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        sock.connect((parsed.hostname, parsed.port))

        # Шаг 1: connect, получаем connection_id
        tid = secrets.randbits(32)
        reply = _exchange(sock, struct.pack(">QII", UDP_MAGIC, 0, tid), 0, tid, 16)
        (connection_id,) = struct.unpack_from(">Q", reply, 8)

        # Шаг 2: announce
        tid = secrets.randbits(32)
        packet = struct.pack(
            ">QII20s20sQQQIIIiH",
            connection_id, 1, tid, info_hash, peer_id,
            0, left, 0,                  # downloaded, left, uploaded
            2, 0,                        # event = started, IP определит трекер
            secrets.randbits(32), -1, PORT)
        reply = _exchange(sock, packet, 1, tid, 20)
        return parse_compact(reply[20:])


def get_peers(meta: torrent.Torrent, peer_id: bytes, log=print, left=None):
    """Опросить все трекеры и объединить списки пиров без повторов."""
    handlers = {"http": announce_http, "https": announce_http, "udp": announce_udp}
    peers = set()
    if left is None:
        left = meta.total_length
    for url in meta.trackers:
        try:
            # только эти схемы: file:// и другие из чужого файла не открываем
            handler = handlers.get(urllib.parse.urlsplit(url).scheme)
            if handler is None:
                raise TrackerError("неподдерживаемый протокол")
            found = handler(url, meta.info_hash, peer_id, left)
        except (OSError, ValueError, KeyError, TypeError, AttributeError,
                http.client.HTTPException, TrackerError) as error:
            log(f"  {url}: ошибка: {error}")
            continue
        log(f"  {url}: пиров {len(found)}")
        peers.update(found)
    return sorted(peers)


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("Использование: python tracker.py файл.torrent")
    meta = torrent.load(sys.argv[1])
    print(f"Опрашиваю трекеры для «{meta.name}»:")
    peers = get_peers(meta, make_peer_id())
    print(f"Всего уникальных пиров: {len(peers)}")
    for ip, port in peers[:20]:
        print(f"  {ip}:{port}")


if __name__ == "__main__":
    main()
