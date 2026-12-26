"""Создать .torrent для своего файла: python create.py файл [адрес_трекера]"""
import hashlib
import sys
from pathlib import Path

import bencode

PIECE = 256 * 1024


def create(path: str, announce: str = "", folder: str = ".") -> Path:
    source = Path(path)
    if source.stat().st_size == 0:
        raise ValueError("файл пустой, раздавать нечего")
    hashes = []
    with open(source, "rb") as file:
        while chunk := file.read(PIECE):
            hashes.append(hashlib.sha1(chunk).digest())
    meta = {b"info": {b"name": source.name.encode(), b"length": source.stat().st_size,
                      b"piece length": PIECE, b"pieces": b"".join(hashes)}}
    if announce:
        meta[b"announce"] = announce.encode()
    result = Path(folder, source.name + ".torrent")
    result.write_bytes(bencode.encode(meta))
    return result


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit("Использование: python create.py файл [адрес_трекера]")
    print(f"Создан {create(*sys.argv[1:])}")
