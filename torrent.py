"""Чтение .torrent-файла. Запуск: python torrent.py файл.torrent"""
import hashlib
import sys
from dataclasses import dataclass
from pathlib import Path

import bencode


@dataclass
class Torrent:
    name: str
    info_hash: bytes            # SHA-1 от словаря info: идентификатор раздачи
    piece_length: int
    piece_hashes: list[bytes]   # SHA-1 каждой части
    files: list[tuple[str, int]]
    trackers: list[str]

    @property
    def total_length(self) -> int:
        return sum(size for _, size in self.files)


def _text(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")


def _safe(raw: bytes) -> str:
    """Имя файла из .torrent не должно выводить за пределы папки загрузки."""
    part = _text(raw)
    if part in ("", ".", "..") or any(c in part for c in "/\\:\0"):
        raise ValueError(f"опасное имя файла: {part!r}")
    return part


def load(path: str) -> Torrent:
    meta = bencode.decode(Path(path).read_bytes())
    info = meta[b"info"]
    name = _safe(info[b"name"])

    pieces = info[b"pieces"]
    if len(pieces) % 20:
        raise ValueError("поле pieces повреждено")
    hashes = [pieces[i:i + 20] for i in range(0, len(pieces), 20)]

    if b"files" in info:        # раздача из нескольких файлов
        files = [("/".join([name, *map(_safe, f[b"path"])]), f[b"length"])
                 for f in info[b"files"]]
    else:                       # один файл
        files = [(name, info[b"length"])]

    trackers = []
    if b"announce" in meta:
        trackers.append(_text(meta[b"announce"]))
    for tier in meta.get(b"announce-list", []):
        for url in map(_text, tier):
            if url not in trackers:
                trackers.append(url)

    torrent = Torrent(
        name=name,
        info_hash=hashlib.sha1(bencode.encode(info)).digest(),
        piece_length=info[b"piece length"],
        piece_hashes=hashes,
        files=files,
        trackers=trackers,
    )
    if any(length < 0 for _, length in files):
        raise ValueError("отрицательный размер файла")
    size, step = torrent.total_length, torrent.piece_length
    if step <= 0 or len(hashes) != (size + step - 1) // step:
        raise ValueError("число частей не соответствует размеру файлов")
    return torrent


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("Использование: python torrent.py файл.torrent")
    t = load(sys.argv[1])
    print(f"Имя:       {t.name}")
    print(f"info_hash: {t.info_hash.hex()}")
    print(f"Размер:    {t.total_length} байт ({t.total_length / 2**20:.1f} МиБ)")
    print(f"Частей:    {len(t.piece_hashes)} по {t.piece_length // 1024} КиБ")
    print("Файлы:")
    for path, size in t.files:
        print(f"  {path} ({size} байт)")
    print("Трекеры:")
    for url in t.trackers or ["нет"]:
        print(f"  {url}")


if __name__ == "__main__":
    main()
