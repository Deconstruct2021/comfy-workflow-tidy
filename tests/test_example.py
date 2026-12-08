"""The checked-in example is synthetic and matches the documented report."""

from __future__ import annotations

from pathlib import Path

from comfy_workflow_tidy import Options, tidy_text
from comfy_workflow_tidy.report import render

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "messy-ui.json"
GOLDEN = ROOT / "examples" / "tidy-ui.json"


def _report():
    return tidy_text(EXAMPLE.read_text(encoding="utf-8"), Options())


def test_checked_in_tidy_matches_the_tool():
    report = _report()
    golden = GOLDEN.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n")
    assert report.text == golden
    assert "prompt text" in report.text
    assert "model.safetensors" in report.text
    assert "C:/models" not in report.text
    assert report.format == "ui"
    again = tidy_text(report.text, Options())
    assert again.text == report.text
    assert again.changed is False


def test_readme_sample_matches_the_example_report():
    summary = render(_report()).strip()
    readme = (ROOT / "README.md").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert summary in readme
    assert "does not phone home" in readme
    assert "prompt text" in readme
