"""Read and write ComfyUI workflow text stored in PNG chunks. Stdlib only."""

from __future__ import annotations

import struct
import zlib

from comfy_workflow_tidy.tidy import TidyError

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_TEXT_TAGS = {b"tEXt", b"zTXt", b"iTXt"}
_WORKFLOW_KEYS = ("workflow", "prompt")
_MAX_TEXT = 32 * 1024 * 1024


def sniff(data: bytes) -> str:
    """Return png, webp, or text."""

    if data.startswith(PNG_SIGNATURE):
        return "png"
    if len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "webp"
    return "text"


def read_workflow_chunks(data: bytes) -> dict[str, str]:
    """Return the last workflow and prompt text chunks. Other chunks are ignored."""

    found: dict[str, str] = {}
    for chunk in _parse(data):
        if chunk.tag not in _TEXT_TAGS:
            continue
        keyword, text = _decode_text_chunk(chunk.tag, chunk.payload)
        if keyword in _WORKFLOW_KEYS:
            found[keyword] = text
    return found


def replace_workflow_chunks(data: bytes, replacements: dict[str, str]) -> bytes:
    """Copy the PNG, drop old workflow and prompt chunks, and write the replacements."""

    chunks = _parse(data)
    if not any(chunk.tag == b"IEND" for chunk in chunks):
        raise TidyError("PNG has no end chunk")
    out = [PNG_SIGNATURE]
    for chunk in chunks:
        if chunk.tag in _TEXT_TAGS:
            keyword, _text = _decode_text_chunk(chunk.tag, chunk.payload)
            if keyword in _WORKFLOW_KEYS:
                continue
        if chunk.tag == b"IEND":
            for key in _WORKFLOW_KEYS:
                if key in replacements:
                    out.append(_encode(b"iTXt", _itxt_payload(key, replacements[key])))
        out.append(chunk.raw)
    return b"".join(out)


class _Chunk:
    def __init__(self, raw: bytes, tag: bytes, payload: bytes) -> None:
        self.raw = raw
        self.tag = tag
        self.payload = payload


def _parse(data: bytes) -> list[_Chunk]:
    if not data.startswith(PNG_SIGNATURE):
        raise TidyError("not a PNG file")
    chunks: list[_Chunk] = []
    index = len(PNG_SIGNATURE)
    while index < len(data):
        if index + 8 > len(data):
            raise TidyError("PNG chunk is truncated")
        length = struct.unpack(">I", data[index : index + 4])[0]
        tag = data[index + 4 : index + 8]
        start = index + 8
        end = start + length
        if end + 4 > len(data):
            raise TidyError("PNG chunk is truncated")
        payload = data[start:end]
        crc = struct.unpack(">I", data[end : end + 4])[0]
        expect = zlib.crc32(tag + payload) & 0xFFFFFFFF
        if crc != expect:
            raise TidyError("PNG checksum does not match")
        raw = data[index : end + 4]
        chunks.append(_Chunk(raw, tag, payload))
        index = end + 4
        if tag == b"IEND":
            break
    if not chunks:
        raise TidyError("PNG chunk is truncated")
    return chunks


def _encode(tag: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)


def _itxt_payload(keyword: str, text: str) -> bytes:
    try:
        key = keyword.encode("latin-1")
    except UnicodeError as exc:
        raise TidyError("PNG keyword is not Latin-1") from exc
    if not key or b"\x00" in key:
        raise TidyError("PNG keyword is empty")
    # Flag and method are 0. Language and translated keyword are empty.
    return key + b"\x00\x00\x00\x00\x00" + text.encode("utf-8")


def _decode_text_chunk(tag: bytes, payload: bytes) -> tuple[str, str]:
    keyword, rest = _split_keyword(payload)
    if tag == b"tEXt":
        return keyword, _decode_bytes(rest)
    if tag == b"zTXt":
        if not rest:
            raise TidyError("PNG text chunk is truncated")
        if rest[0] != 0:
            raise TidyError("PNG text chunk compression is not supported")
        return keyword, _decode_bytes(_decompress(rest[1:]))
    if tag == b"iTXt":
        if len(rest) < 2:
            raise TidyError("PNG text chunk is truncated")
        flag = rest[0]
        rest = rest[2:]
        lang = rest.find(b"\x00")
        if lang < 0:
            raise TidyError("PNG text chunk is truncated")
        rest = rest[lang + 1 :]
        translated = rest.find(b"\x00")
        if translated < 0:
            raise TidyError("PNG text chunk is truncated")
        text = rest[translated + 1 :]
        if flag == 1:
            text = _decompress(text)
        elif flag != 0:
            raise TidyError("PNG text chunk compression is not supported")
        return keyword, _decode_bytes(text)
    raise TidyError("PNG text chunk is truncated")


def _split_keyword(payload: bytes) -> tuple[str, bytes]:
    sep = payload.find(b"\x00")
    if sep <= 0:
        raise TidyError("PNG text chunk is truncated")
    return payload[:sep].decode("latin-1"), payload[sep + 1 :]


def _decode_bytes(raw: bytes) -> str:
    try:
        return raw.decode("utf-8")
    except UnicodeError:
        return raw.decode("latin-1")


def _decompress(data: bytes) -> bytes:
    decoder = zlib.decompressobj()
    out = bytearray()
    view = memoryview(data)
    index = 0
    step = 1 << 16
    try:
        while index < len(view):
            out.extend(decoder.decompress(view[index : index + step]))
            index += step
            if len(out) > _MAX_TEXT:
                raise TidyError("PNG text chunk is too large")
        out.extend(decoder.flush())
    except zlib.error as exc:
        raise TidyError("PNG text chunk could not be decompressed") from exc
    if len(out) > _MAX_TEXT:
        raise TidyError("PNG text chunk is too large")
    return bytes(out)
