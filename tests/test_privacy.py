"""Path reduction and share redaction. Reports never repeat removed text."""

from __future__ import annotations

import json

from comfy_workflow_tidy import Options, tidy_text
from comfy_workflow_tidy.report import render


def _dumps(value: object) -> str:
    return json.dumps(value)


def _ui(value: str) -> dict:
    return {
        "nodes": [{"id": 1, "type": "CheckpointLoaderSimple", "widgets_values": [value]}],
        "links": [],
    }


def _tidy(value: str, **kwargs: bool):
    return tidy_text(_dumps(_ui(value)), Options(**kwargs))


def _joined(*parts: str) -> str:
    return "".join(parts)


def test_absolute_and_home_paths_become_the_file_name():
    cases = [
        "C:/models/model.safetensors",
        "C:\\models\\model.safetensors",
        "C:/My Models/model.safetensors",
        "~/models/model.safetensors",
        "/opt/models/model.safetensors",
        _joined("/", "home", "/name/model.safetensors"),
        _joined("/", "Users", "/name/model.safetensors"),
        _joined("\\\\", "server\\share\\model.safetensors"),
    ]
    for raw in cases:
        report = _tidy(raw)
        parsed = json.loads(report.text)
        assert parsed["nodes"][0]["widgets_values"] == ["model.safetensors"], raw
        assert raw not in report.text
        assert any(item.kind == "path.basename" for item in report.findings)


def test_relative_paths_urls_and_prompts_stay():
    for raw in (
        "model.safetensors",
        "loras/model.safetensors",
        "https://example.com/models/model.safetensors",
        "prompt text",
        "see C:/models/model.safetensors today",
    ):
        parsed = json.loads(_tidy(raw).text)
        assert parsed["nodes"][0]["widgets_values"] == [raw]


def test_keep_paths_leaves_absolute_paths_until_share():
    raw = "C:/models/model.safetensors"
    kept = json.loads(_tidy(raw, keep_paths=True).text)
    assert kept["nodes"][0]["widgets_values"] == [raw]
    shared = json.loads(_tidy(raw, keep_paths=True, share=True).text)
    assert shared["nodes"][0]["widgets_values"] == ["model.safetensors"]


def test_share_redacts_a_credential_without_echoing_it():
    secret = _joined("sk-", "SENTINEL", "A" * 16)
    report = _tidy(secret, share=True)
    assert secret not in report.text
    assert "SENTINEL" not in report.text
    assert "<redacted>" in report.text
    summary = render(report)
    payload = render(report, json_report=True)
    assert "SENTINEL" not in summary
    assert "SENTINEL" not in payload
    assert any(item.kind == "share.credential" for item in report.findings)


def test_default_tidy_keeps_a_credential_out_of_the_summary():
    secret = _joined("sk-", "SENTINEL", "A" * 16)
    report = _tidy(secret)
    assert secret in report.text
    assert "SENTINEL" not in render(report)
    assert "SENTINEL" not in render(report, json_report=True)


def test_share_covers_common_token_shapes():
    secrets = [
        _joined("hf_", "a" * 24),
        _joined("ghp_", "a" * 24),
        _joined("github_pat_", "a" * 24),
        _joined("glpat-", "a" * 24),
        _joined("AKIA", "TEST", "0" * 12),
        _joined("xoxb-", "a" * 16),
        _joined("AIza", "a" * 24),
        "Bearer " + ("b" * 16),
        "api_key=" + ("c" * 12),
    ]
    for secret in secrets:
        report = _tidy(secret, share=True)
        assert secret not in report.text
        assert "<redacted>" in report.text


def test_share_redacts_email_userinfo_and_blobs():
    address = _joined("person", "@", "example.com")
    email = _tidy(address, share=True)
    assert address not in email.text
    assert "person" not in email.text
    assert "<redacted-email>" in email.text
    assert address not in render(email)

    url = _joined("https://name:secret", "@", "example.com", "/a")
    userinfo = _tidy(url, share=True)
    parsed = json.loads(userinfo.text)
    assert parsed["nodes"][0]["widgets_values"] == ["https://example.com/a"]
    assert "name:secret" not in userinfo.text

    data_uri = "data:image/png;base64," + ("A" * 48) + "+/=="
    blob = _tidy(data_uri, share=True)
    assert data_uri not in blob.text
    assert "<redacted-blob>" in blob.text

    raw_blob = ("ABCD" * 80) + "+/=="
    long_blob = _tidy(raw_blob, share=True)
    assert raw_blob not in long_blob.text
    assert json.loads(long_blob.text)["nodes"][0]["widgets_values"] == ["<redacted-blob>"]


def test_share_leaves_ordinary_prompt_text():
    raw = "prompt text that is long enough to stay as a prompt"
    parsed = json.loads(_tidy(raw, share=True).text)
    assert parsed["nodes"][0]["widgets_values"] == [raw]


def test_short_token_label_is_not_a_credential():
    raw = "token: short"
    parsed = json.loads(_tidy(raw, share=True).text)
    assert parsed["nodes"][0]["widgets_values"] == [raw]


def test_share_is_idempotent_and_omits_removed_text_from_the_json_report():
    secret = _joined("sk-", "SENTINEL", "A" * 16)
    address = _joined("person", "@", "example.com")
    raw = _ui(secret + " " + address)
    # The widget is one string that contains both, not a pure path.
    report = tidy_text(_dumps(raw), Options(share=True))
    assert "SENTINEL" not in report.text
    assert address not in report.text
    again = tidy_text(report.text, Options(share=True))
    assert again.text == report.text
    assert again.changed is False
    payload = json.loads(render(report, json_report=True))
    assert "text" not in payload
    assert "value" not in payload
    assert payload["share"] is True


def test_report_path_hides_a_credential_shaped_key():
    secret = _joined("sk-", "SENTINEL", "A" * 16)
    raw = {
        "nodes": [{"id": 1, "type": "Note", "properties": {secret: "C:/models/model.safetensors"}}],
        "links": [],
    }
    report = tidy_text(_dumps(raw), Options())
    summary = render(report)
    assert "SENTINEL" not in summary
    assert "SENTINEL" not in render(report, json_report=True)
    assert any(item.kind == "path.basename" for item in report.findings)
