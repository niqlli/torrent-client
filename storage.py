"""Файлы раздачи: создание, проверка уже скачанного, чтение и запись частей."""
import hashlib
from pathlib import Path


class Storage:
    def __init__(self, meta, folder: str):
        base = Path(folder).resolve()
        self.piece_length = meta.piece_length
        self.total_length = meta.total_length
        self.files = []                 # (путь, начало в общем потоке, размер)
        offset = 0
        for name, size in meta.files:
            path = (base / name).resolve()
            if not path.is_relative_to(base):
                raise ValueError(f"файл выходит за пределы папки: {name}")
            self.files.append((path, offset, size))
            offset += size

        # метка «загрузка не закончена»: только с ней можно дописывать файлы
        self.marker = base / f".{meta.info_hash.hex()}.part"
        existing = [path for path, _, _ in self.files if path.exists()]
        resume = self.marker.exists()

        if existing and not resume:
            # файлы без метки годятся только целыми: чужие данные не трогаем
            sizes_ok = all(p.is_file() and p.stat().st_size == size
                           for p, _, size in self.files)
            self.have = self._verify(meta) if sizes_ok else set()
            if len(self.have) != len(meta.piece_hashes):
                raise FileExistsError(f"файл уже существует: {existing[0]}")
            return

        base.mkdir(parents=True, exist_ok=True)
        self.marker.touch()
        for path, _, size in self.files:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "r+b" if path.exists() else "xb") as file:
                file.truncate(size)
        self.have = self._verify(meta) if resume else set()

    def _verify(self, meta) -> set[int]:
        """Какие части на диске совпадают с хэшами из .torrent."""
        good = set()
        for index, expected in enumerate(meta.piece_hashes):
            start = index * self.piece_length
            length = min(self.piece_length, self.total_length - start)
            if hashlib.sha1(self.read(index, 0, length)).digest() == expected:
                good.add(index)
        return good

    def _spans(self, start: int, length: int):
        """Часть может начинаться в одном файле и заканчиваться в другом."""
        end = start + length
        for path, offset, size in self.files:
            left, right = max(start, offset), min(end, offset + size)
            if left < right:
                yield path, left - offset, left - start, right - start

    def read(self, index: int, begin: int, length: int) -> bytes:
        chunks = []
        for path, position, low, high in self._spans(
                index * self.piece_length + begin, length):
            with open(path, "rb") as file:
                file.seek(position)
                chunks.append(file.read(high - low))
        return b"".join(chunks)

    def write(self, index: int, data: bytes):
        for path, position, low, high in self._spans(
                index * self.piece_length, len(data)):
            with open(path, "r+b") as file:
                file.seek(position)
                file.write(data[low:high])

    def complete(self):
        self.marker.unlink(missing_ok=True)
