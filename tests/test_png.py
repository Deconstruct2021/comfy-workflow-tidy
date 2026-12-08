"""PNG workflow and prompt chunks. Fixtures are built in memory."""

from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path

import pytest

from comfy_workflow_tidy.cli import main
from comfy_workflow_tidy.png import read_workflow_chunks, replace_workflow_chunks
from comfy_workflow_tidy.tidy import TidyError

_SIG = b"\x89PNG\r\n\x1a\n"


def _chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def _png(*parts: bytes) -> bytes:
    ihdr = _chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
    scan = zlib.compress(b"\x00\x00\x00\x00")
    return _SIG + ihdr + b"".join(parts) + _chunk(b"IDAT", scan) + _chunk(b"IEND", b"")


def _text(keyword: str, text: str) -> bytes:
    return _chunk(b"tEXt", keyword.encode("latin-1") + b"\x00" + text.encode("utf-8"))


def _ztxt(keyword: str, text: str) -> bytes:
    payload = keyword.encode("latin-1") + b"\x00\x00" + zlib.compress(text.encode("utf-8"))
    return _chunk(b"zTXt", payload)


def _itxt(keyword: str, text: str, compressed: bool) -> bytes:
    body = zlib.compress(text.encode("utf-8")) if compressed else text.encode("utf-8")
    flag = b"\x01" if compressed else b"\x00"
    payload = keyword.encode("latin-1") + b"\x00" + flag + b"\x00\x00\x00" + body
    return _chunk(b"iTXt", payload)


def _workflow() -> str:
    return json.dumps(
        {
            "last_node_id": 2,
            "nodes": [
                {"id": 2, "type": "Note", "pos": [1.2, 3.8], "widgets_values": ["prompt text"]},
                {
                    "id": 1,
                    "type": "CheckpointLoaderSimple",
                    "widgets_values": ["C:/SECRETDIR/model.safetensors"],
                },
            ],
            "links": [[7, 50, 0, 2, 0, "CLIP"]],
        }
    )


def _prompt() -> str:
    return json.dumps(
        {
            "3": {
                "class_type": "VAELoader",
                "inputs": {"vae_name": "C:/SECRETDIR/model.safetensors"},
            }
        }
    )


def test_text_itxt_and_ztxt_chunks_round_trip():
    raw = _workflow()
    chunks = {
        "tEXt": read_workflow_chunks(_png(_text("workflow", raw))),
        "iTXt": read_workflow_chunks(_png(_itxt("workflow", raw, compressed=False))),
        "iTXt-zlib": read_workflow_chunks(_png(_itxt("workflow", raw, compressed=True))),
        "zTXt": read_workflow_chunks(_png(_ztxt("prompt", _prompt()))),
    }
    assert chunks["tEXt"]["workflow"] == raw
    assert chunks["iTXt"]["workflow"] == raw
    assert chunks["iTXt-zlib"]["workflow"] == raw
    assert json.loads(chunks["zTXt"]["prompt"])["3"]["class_type"] == "VAELoader"


def test_replace_keeps_the_image_and_only_the_cleaned_chunks():
    title = _chunk(b"tEXt", b"Title\x00plate")
    original = _png(title, _text("workflow", _workflow()), _ztxt("prompt", _prompt()))
    cleaned = {"workflow": "{}\n", "prompt": "{}\n"}
    updated = replace_workflow_chunks(original, cleaned)
    assert updated.startswith(_SIG)
    found = read_workflow_chunks(updated)
    assert found == cleaned
    assert b"Title" in updated
    assert b"SECRETDIR" not in updated
    assert b"IDAT" in updated


def test_png_without_a_workflow_chunk_is_an_error(tmp_path: Path):
    source = tmp_path / "plate.png"
    source.write_bytes(_png())
    from contextlib import redirect_stderr, redirect_stdout
    import io

    err = io.StringIO()
    with redirect_stdout(io.StringIO()), redirect_stderr(err):
        code = main([str(source)])
    assert code == 64
    assert "no workflow or prompt" in err.getvalue()


def test_bad_checksum_does_not_echo_bytes():
    broken = bytearray(_png(_text("workflow", "{}")))
    broken[-20] ^= 0xFF
    with pytest.raises(TidyError, match="checksum") as caught:
        read_workflow_chunks(bytes(broken))
    assert "SECRETDIR" not in str(caught.value)
    assert read_workflow_chunks(_png()) == {}


def test_cli_writes_json_and_a_png_copy_without_touching_the_input(tmp_path: Path):
    source = tmp_path / "plate.png"
    original = _png(_text("workflow", _workflow()))
    source.write_bytes(original)
    output = tmp_path / "tidy.json"
    copy = tmp_path / "plate-tidy.png"
    from contextlib import redirect_stderr, redirect_stdout
    import io

    stdout = io.StringIO()
    stderr = io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        code = main([str(source), "-o", str(output), "--png-out", str(copy), "--quiet"])
    assert code == 0
    assert source.read_bytes() == original
    tidied = json.loads(output.read_text(encoding="utf-8"))
    assert tidied["nodes"][0]["widgets_values"] == ["model.safetensors"]
    assert "SECRETDIR" not in output.read_text(encoding="utf-8")
    assert stdout.getvalue() == ""
    found = read_workflow_chunks(copy.read_bytes())
    assert "SECRETDIR" not in found["workflow"]
    assert "model.safetensors" in found["workflow"]
    assert "prompt text" in found["workflow"]


def test_both_chunks_are_tidied_without_touching_the_input(tmp_path: Path):
    source = tmp_path / "plate.png"
    original = _png(_text("workflow", _workflow()), _ztxt("prompt", _prompt()))
    source.write_bytes(original)
    output = tmp_path / "tidy.json"
    copy = tmp_path / "plate-tidy.png"
    from contextlib import redirect_stderr, redirect_stdout
    import io

    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        code = main([str(source), "-o", str(output), "--png-out", str(copy), "--quiet"])
    assert code == 0
    assert source.read_bytes() == original
    body = json.loads(output.read_text(encoding="utf-8"))
    assert body["workflow"]["nodes"][0]["type"] == "CheckpointLoaderSimple"
    assert body["prompt"]["3"]["inputs"]["vae_name"] == "model.safetensors"
    assert "SECRETDIR" not in output.read_text(encoding="utf-8")
    found = read_workflow_chunks(copy.read_bytes())
    assert "SECRETDIR" not in found["workflow"]
    assert "SECRETDIR" not in found["prompt"]
    assert b"IDAT" in copy.read_bytes()


def test_png_out_refuses_the_input_path(tmp_path: Path):
    source = tmp_path / "plate.png"
    original = _png(_text("workflow", _workflow()))
    source.write_bytes(original)
    from contextlib import redirect_stderr, redirect_stdout
    import io

    err = io.StringIO()
    with redirect_stdout(io.StringIO()), redirect_stderr(err):
        code = main([str(source), "--png-out", str(source.resolve())])
    assert code == 64
    assert "different --png-out" in err.getvalue()
    assert source.read_bytes() == original

    err = io.StringIO()
    with redirect_stdout(io.StringIO()), redirect_stderr(err):
        code = main([str(source), "--in-place"])
    assert code == 64
    assert "--png-out" in err.getvalue()
    assert source.read_bytes() == original
