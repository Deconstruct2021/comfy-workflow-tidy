"""Needs report: custom classes and file base names, for UI and API workflows."""

from __future__ import annotations

import json
from pathlib import Path

from comfy_workflow_tidy.needs import load_core_nodes, needs_text, render_needs

ROOT = Path(__file__).resolve().parents[1]


def _ui() -> dict:
    return {
        "nodes": [
            {
                "id": 4,
                "type": "ExampleCustom",
                "widgets_values": ["loras/model.safetensors"],
            },
            {
                "id": 1,
                "type": "CheckpointLoaderSimple",
                "widgets_values": ["C:/SECRETDIR/model.safetensors"],
            },
            {
                "id": 2,
                "type": "LoraLoader",
                "widgets_values": ["model.safetensors", 1.0, 1.0],
            },
            {
                "id": 3,
                "type": "UpscaleModelLoader",
                "widgets_values": ["model.safetensors"],
            },
            {"id": 5, "type": "CLIPTextEncode", "widgets_values": ["prompt text"]},
            {"id": 6, "type": "VAELoader", "widgets_values": ["pixel_space"]},
        ],
        "links": [],
    }


def test_core_list_is_commented_and_keeps_the_legacy_id():
    names = load_core_nodes()
    assert "CheckpointLoaderSimple" in names
    assert "KSampler" in names
    assert "UpscaleModelLoader" in names
    assert "Reroute" in names
    assert "ExampleCustom" not in names
    assert "ConditioningAverage " in names
    assert not any(name.startswith("#") or not name.strip() for name in names)


def test_ui_needs_lists_custom_nodes_and_base_names():
    report = needs_text(json.dumps(_ui()))
    assert report.format == "ui"
    assert [(item.class_type, item.node_id) for item in report.custom_nodes] == [("ExampleCustom", "4")]
    kinds = {(item.kind, item.name, item.node_id, item.field) for item in report.files}
    assert ("model", "model.safetensors", "1", "ckpt_name") in kinds
    assert ("lora", "model.safetensors", "2", "lora_name") in kinds
    assert ("upscaler", "model.safetensors", "3", "model_name") in kinds
    assert ("other", "model.safetensors", "4", "widgets_values[0]") in kinds
    assert all(item.field != "widgets_values[0]" or item.node_id == "4" for item in report.files)
    rendered = render_needs(report)
    assert "SECRETDIR" not in rendered
    assert "C:/" not in rendered
    assert "prompt text" not in rendered
    assert "pixel_space" not in rendered
    assert "ExampleCustom" in rendered
    assert "LoRA" in rendered


def test_api_needs_uses_input_field_names():
    raw = {
        "10": {
            "class_type": "ControlNetLoader",
            "inputs": {"control_net_name": "folder/model.safetensors"},
        },
        "2": {
            "class_type": "ExampleCustom",
            "inputs": {"seed": 1, "note": "prompt text"},
        },
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "model.safetensors"}},
    }
    report = needs_text(json.dumps(raw))
    assert report.format == "api"
    assert [item.node_id for item in report.custom_nodes] == ["2"]
    fields = {(item.kind, item.field, item.node_id) for item in report.files}
    assert ("controlnet", "control_net_name", "10") in fields
    assert ("vae", "vae_name", "3") in fields
    assert all(item.name == "model.safetensors" for item in report.files)


def test_json_and_markdown_do_not_include_directories():
    report = needs_text(json.dumps(_ui()))
    for style in ("json", "markdown"):
        text = render_needs(report, style)
        assert "SECRETDIR" not in text
        assert "loras/" not in text
        if style == "json":
            payload = json.loads(text)
            assert payload["custom_nodes"][0]["class_type"] == "ExampleCustom"
            assert payload["files"][0]["kind"] == "model"
        else:
            assert "# Needs" in text
            assert "`ExampleCustom`" in text


def test_readme_needs_sample_matches_the_example():
    raw = (ROOT / "examples" / "needs-ui.json").read_text(encoding="utf-8")
    summary = render_needs(needs_text(raw)).strip()
    readme = (ROOT / "README.md").read_text(encoding="utf-8").replace("\r\n", "\n")
    assert summary in readme
    assert "WebP is not supported" in readme
    assert "tEXt" in readme
    assert "iTXt" in readme
    assert "zTXt" in readme
    assert "core_nodes.txt" in readme


def test_nested_subgraph_custom_node_is_listed():
    raw = {
        "nodes": [
            {
                "id": 1,
                "type": "Note",
                "subgraph": {
                    "nodes": [{"id": 9, "type": "ExampleCustom", "widgets_values": []}],
                    "links": [],
                },
            }
        ],
        "links": [],
    }
    report = needs_text(json.dumps(raw))
    assert [(item.class_type, item.node_id) for item in report.custom_nodes] == [("ExampleCustom", "9")]
