"""Кодирование и декодирование формата Bencode (BEP 3)."""


class BencodeError(ValueError):
    pass


def decode(data: bytes):
    value, end = _decode(data, 0)
    if end != len(data):
        raise BencodeError(f"лишние данные с позиции {end}")
    return value


def _decode(data: bytes, i: int, depth: int = 0):
    if depth > 100:
        raise BencodeError("слишком большая вложенность")
    if i >= len(data):
        raise BencodeError("неожиданный конец данных")
    c = data[i:i + 1]

    if c == b"i":                      # целое: i42e
        end = data.find(b"e", i)
        if end == -1:
            raise BencodeError("число без завершающего 'e'")
        return _to_int(data[i + 1:end]), end + 1

    if c == b"l":                      # список: l...e
        i += 1
        items = []
        while data[i:i + 1] != b"e":
            item, i = _decode(data, i, depth + 1)
            items.append(item)
        return items, i + 1

    if c == b"d":                      # словарь: d<ключ><значение>...e
        i += 1
        result = {}
        while data[i:i + 1] != b"e":
            key, i = _decode(data, i, depth + 1)
            if not isinstance(key, bytes):
                raise BencodeError("ключ словаря должен быть строкой")
            result[key], i = _decode(data, i, depth + 1)
        return result, i + 1

    if c.isdigit():                    # строка: 4:spam
        colon = data.find(b":", i)
        if colon == -1:
            raise BencodeError("строка без ':'")
        start = colon + 1
        end = start + _to_int(data[i:colon])
        if end > len(data):
            raise BencodeError("строка обрезана")
        return data[start:end], end

    raise BencodeError(f"неизвестный тип на позиции {i}")


def _to_int(raw: bytes) -> int:
    digits = raw[1:] if raw.startswith(b"-") else raw
    if not digits.isdigit() or raw == b"-0" or (len(digits) > 1 and digits.startswith(b"0")):
        raise BencodeError(f"некорректное число: {raw!r}")
    return int(raw)


def encode(value) -> bytes:
    if isinstance(value, int):
        return b"i%de" % value
    if isinstance(value, bytes):
        return b"%d:%s" % (len(value), value)
    if isinstance(value, list):
        return b"l" + b"".join(map(encode, value)) + b"e"
    if isinstance(value, dict):        # ключи обязаны быть отсортированы
        return b"d" + b"".join(encode(k) + encode(value[k]) for k in sorted(value)) + b"e"
    raise BencodeError(f"тип не поддерживается: {type(value).__name__}")
