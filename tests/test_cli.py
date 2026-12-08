"""CLI exit codes, stdin, and reports that do not repeat removed text."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from comfy_workflow_tidy.cli import main

ROOT = Path(__file__).resolve().parents[1]


def _workflow() -> dict:
    return {
        "nodes": [
            {
                "id": 1,
                "type": "CheckpointLoaderSimple",
                "widgets_values": ["C:/models/model.safetensors"],
            }
        ],
        "links": [],
    }


def _run(argv: list[str], stdin: str = "") -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        code = main(argv)
    return code, stdout.getvalue(), stderr.getvalue()


def test_stdout_is_the_workflow_and_stderr_is_the_summary(tmp_path: Path):
    path = tmp_path / "workflow.json"
    path.write_text(json.dumps(_workflow()), encoding="utf-8")
    code, out, err = _run([str(path)])
    assert code == 0
    assert json.loads(out)["nodes"][0]["widgets_values"] == ["model.safetensors"]
    assert "C:/models" not in err
    assert "model.safetensors" not in err
    assert "Format: ui" in err
    assert "Changed: yes" in err


def test_output_file_and_quiet(tmp_path: Path):
    source = tmp_path / "workflow.json"
    source.write_text(json.dumps(_workflow()), encoding="utf-8")
    target = tmp_path / "tidy.json"
    code, out, err = _run([str(source), "-o", str(target), "--quiet"])
    assert code == 0
    assert out == ""
    assert err == ""
    assert json.loads(target.read_text(encoding="utf-8"))["nodes"][0]["widgets_values"] == [
        "model.safetensors"
    ]


def test_check_clean_and_dirty(tmp_path: Path):
    source = tmp_path / "workflow.json"
    source.write_text(json.dumps(_workflow()), encoding="utf-8")
    code, out, err = _run([str(source), "--check"])
    assert code == 1
    assert out == ""
    assert "Changed: yes" in err
    assert source.read_text(encoding="utf-8") == json.dumps(_workflow())

    tidied = _run([str(source)])[1]
    source.write_text(tidied, encoding="utf-8", newline="\n")
    code, out, err = _run([str(source), "--check", "--quiet"])
    assert code == 0
    assert out == ""
    assert err == ""
    assert source.read_text(encoding="utf-8") == tidied


def test_in_place_replaces_the_file(tmp_path: Path):
    source = tmp_path / "workflow.json"
    source.write_text(json.dumps(_workflow()), encoding="utf-8")
    code, out, _err = _run([str(source), "--in-place", "--quiet"])
    assert code == 0
    assert out == ""
    assert json.loads(source.read_text(encoding="utf-8"))["nodes"][0]["widgets_values"] == [
        "model.safetensors"
    ]
    assert list(tmp_path.glob(".comfy-tidy-*")) == []


def test_stdin_and_json_report(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(_workflow())))
    code, out, err = _run(["-", "--json"])
    assert code == 0
    assert "model.safetensors" in out
    payload = json.loads(err)
    assert payload["format"] == "ui"
    assert payload["changed"] is True
    assert payload["counts"]["path.basename"] == 1
    assert "C:/models" not in err


def test_usage_errors(tmp_path: Path):
    source = tmp_path / "workflow.json"
    source.write_text(json.dumps(_workflow()), encoding="utf-8")
    missing = tmp_path / "missing.json"
    code, _out, err = _run([str(missing)])
    assert code == 64
    assert "path not found" in err
    assert str(missing) not in err

    code, _out, err = _run([str(tmp_path)])
    assert code == 64
    assert "not a file" in err

    code, _out, err = _run([str(source), "--check", "-o", str(tmp_path / "out.json")])
    assert code == 64
    assert "--check does not write" in err

    code, _out, err = _run(["-", "--in-place"])
    assert code == 64
    assert "stdin" in err


def test_invalid_json_and_unknown_document_hide_the_body(tmp_path: Path):
    path = tmp_path / "workflow.json"
    path.write_text("{ SENTINEL", encoding="utf-8")
    code, _out, err = _run([str(path)])
    assert code == 64
    assert "invalid JSON" in err
    assert "SENTINEL" not in err

    path.write_bytes(b"\xffSENTINEL")
    code, _out, err = _run([str(path)])
    assert code == 64
    assert "UTF-8" in err
    assert "SENTINEL" not in err

    path.write_text('{"hello": "SENTINEL"}', encoding="utf-8")
    code, _out, err = _run([str(path)])
    assert code == 64
    assert "not a ComfyUI workflow" in err
    assert "SENTINEL" not in err


def test_bom_is_accepted(tmp_path: Path):
    path = tmp_path / "workflow.json"
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps(_workflow()).encode("utf-8"))
    code, out, _err = _run([str(path), "--quiet"])
    assert code == 0
    assert json.loads(out)["nodes"][0]["widgets_values"] == ["model.safetensors"]


def test_version_and_missing_args():
    with pytest.raises(SystemExit) as version:
        _run(["--version"])
    assert version.value.code == 0
    with pytest.raises(SystemExit) as missing:
        _run([])
    assert missing.value.code == 64


def test_output_refuses_the_input_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    source = tmp_path / "workflow.json"
    original = json.dumps(_workflow())
    source.write_text(original, encoding="utf-8")
    code, _out, err = _run([str(source), "-o", str(source)])
    assert code == 64
    assert "--in-place" in err
    assert source.read_text(encoding="utf-8") == original

    monkeypatch.chdir(tmp_path)
    code, _out, err = _run(["workflow.json", "-o", "./workflow.json"])
    assert code == 64
    assert "--in-place" in err
    assert source.read_text(encoding="utf-8") == original


def test_webp_is_rejected(tmp_path: Path):
    path = tmp_path / "image.webp"
    path.write_bytes(b"RIFF" + b"\x00\x00\x00\x00" + b"WEBP" + b"SENTINEL")
    code, _out, err = _run([str(path)])
    assert code == 64
    assert "WebP is not supported" in err
    assert "SENTINEL" not in err
    assert path.read_bytes().endswith(b"SENTINEL")


def test_module_version_entrypoint():
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src")
    completed = subprocess.run(
        [sys.executable, "-m", "comfy_workflow_tidy", "--version"],
        cwd=ROOT,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0
    assert "0.1.0" in completed.stdout
