"""Arquivo .procx (export de processo do SE Suite).

Formato: gzip de um java.io.ObjectOutputStream contendo uma única String com JSON.
Strings Java usam "modified UTF-8" (CESU-8 com \\0 em dois bytes); por isso a escrita gera
JSON só com ASCII (escapes \\uXXXX), que é idêntico nas duas codificações.
"""
import gzip
import json
import struct

MAGIC = b"\xac\xed\x00\x05"
TC_STRING, TC_LONGSTRING = b"t", b"|"


def loads(data: bytes) -> dict:
    raw = gzip.decompress(data)
    if raw[:4] != MAGIC:
        raise ValueError("não é um .procx: stream Java ausente")
    tag = raw[4:5]
    if tag == TC_STRING:
        (n,), start = struct.unpack(">H", raw[5:7]), 7
    elif tag == TC_LONGSTRING:
        (n,), start = struct.unpack(">Q", raw[5:13]), 13
    else:
        raise ValueError(f"tipo de objeto Java inesperado: {tag!r}")
    body = raw[start:start + n]
    if len(body) != n:
        raise ValueError("arquivo truncado")
    text = body.replace(b"\xc0\x80", b"\x00").decode("utf-8", "surrogatepass")
    text = text.encode("utf-16", "surrogatepass").decode("utf-16")  # junta pares surrogate
    return json.loads(text)


def dumps(doc: dict) -> bytes:
    body = json.dumps(doc, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    if len(body) < 0x10000:
        head = TC_STRING + struct.pack(">H", len(body))
    else:
        head = TC_LONGSTRING + struct.pack(">Q", len(body))
    return gzip.compress(MAGIC + head + body)


def processes(doc: dict) -> list[dict]:
    return doc["data"]["PROCESS"]
