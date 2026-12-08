"""Structural tidy: order, geometry, links, and formats."""

from __future__ import annotations

import json

from comfy_workflow_tidy import Options, TidyError, tidy_text

import pytest


def _dumps(value: object) -> str:
    return json.dumps(value)


def _tidy(value: object, **kwargs: bool):
    return tidy_text(_dumps(value), Options(**kwargs))


def _ui(nodes: list[dict] | None = None, links: list | None = None, **extra: object) -> dict:
    document: dict = {
        "nodes": nodes
        if nodes is not None
        else [{"id": 1, "type": "Note", "widgets_values": ["prompt text"]}],
        "links": [] if links is None else links,
    }
    document.update(extra)
    return document


def test_sorts_nodes_links_and_groups_by_id():
    raw = _ui(
        nodes=[{"id": 3, "type": "Note"}, {"id": 1, "type": "Note"}],
        links=[[2, 1, 0, 3, 0, "CLIP"], [1, 1, 0, 3, 0, "MODEL"]],
        groups=[{"id": 2, "title": "group"}, {"id": 1, "title": "group"}],
    )
    parsed = json.loads(_tidy(raw).text)
    assert [node["id"] for node in parsed["nodes"]] == [1, 3]
    assert [link[0] for link in parsed["links"]] == [1, 2]
    assert [group["id"] for group in parsed["groups"]] == [1, 2]


def test_removes_orphan_links_and_clears_dangling_ids():
    raw = _ui(
        nodes=[
            {
                "id": 1,
                "type": "Note",
                "inputs": [{"name": "clip", "type": "CLIP", "link": 7}],
                "outputs": [{"name": "CLIP", "type": "CLIP", "links": [1, 99]}],
            }
        ],
        links=[[1, 1, 0, 1, 0, "CLIP"], [7, 50, 0, 1, 0, "MODEL"]],
    )
    report = _tidy(raw)
    parsed = json.loads(report.text)
    assert parsed["links"] == [[1, 1, 0, 1, 0, "CLIP"]]
    assert parsed["nodes"][0]["inputs"][0]["link"] is None
    assert parsed["nodes"][0]["outputs"][0]["links"] == [1]
    kinds = {item.kind for item in report.findings}
    assert "link.orphan" in kinds
    assert "link.dangling" in kinds


def test_keeps_an_unrecognized_link_shape():
    parsed = json.loads(_tidy(_ui(links=["not-a-link"])).text)
    assert parsed["links"] == ["not-a-link"]


def test_sorts_object_links_and_orders_their_keys():
    raw = _ui(
        nodes=[{"id": 1, "type": "Note"}, {"id": 2, "type": "Note"}],
        links=[
            {"type": "CLIP", "target_slot": 0, "target_id": 2, "origin_slot": 0, "origin_id": 1, "id": 2},
            {"id": 1, "origin_id": 1, "origin_slot": 0, "target_id": 2, "target_slot": 0, "type": "MODEL"},
        ],
    )
    parsed = json.loads(_tidy(raw).text)
    assert [link["id"] for link in parsed["links"]] == [1, 2]
    assert list(parsed["links"][0]) == [
        "id",
        "origin_id",
        "origin_slot",
        "target_id",
        "target_slot",
        "type",
    ]


def test_strips_viewport_and_keeps_other_extra():
    report = _tidy(_ui(extra={"ds": {"scale": 1}, "frontendVersion": "1.0.0"}))
    parsed = json.loads(report.text)
    assert "ds" not in parsed["extra"]
    assert parsed["extra"]["frontendVersion"] == "1.0.0"
    assert any(item.kind == "state.viewport" for item in report.findings)


def test_drops_extra_when_only_the_viewport_was_there():
    parsed = json.loads(_tidy(_ui(extra={"ds": {"scale": 1}})).text)
    assert "extra" not in parsed


def test_rounds_geometry_and_leaves_widget_floats():
    raw = _ui(
        nodes=[
            {
                "id": 1,
                "type": "KSampler",
                "pos": [10.5, -1.5],
                "size": {"0": 20.2, "1": 30},
                "widgets_values": [7.5, 1],
            }
        ],
        groups=[{"id": 1, "title": "group", "bounding": [1.2, 2.2, 3.2, 4.2]}],
    )
    report = _tidy(raw)
    parsed = json.loads(report.text)
    node = parsed["nodes"][0]
    assert node["pos"] == [11, -2]
    assert node["size"] == {"0": 20, "1": 30}
    assert node["widgets_values"] == [7.5, 1]
    assert parsed["groups"][0]["bounding"] == [1, 2, 3, 4]
    assert any(item.kind == "geometry.rounded" for item in report.findings)


def test_does_not_add_a_missing_link_field():
    parsed = json.loads(_tidy(_ui(nodes=[{"id": 1, "type": "Note", "inputs": [{"name": "clip"}]}])).text)
    assert "link" not in parsed["nodes"][0]["inputs"][0]


def test_api_prompt_sorts_numeric_ids_and_keeps_links():
    raw = {
        "10": {
            "inputs": {"seed": 1, "cfg": 7.5, "model": ["2", 0], "text": "prompt text"},
            "class_type": "KSampler",
        },
        "2": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "model.safetensors"}},
    }
    report = _tidy(raw)
    parsed = json.loads(report.text)
    assert list(parsed) == ["2", "10"]
    assert list(parsed["10"]) == ["class_type", "inputs"]
    assert parsed["10"]["inputs"]["cfg"] == 7.5
    assert parsed["10"]["inputs"]["model"] == ["2", 0]
    assert parsed["10"]["inputs"]["text"] == "prompt text"
    assert report.format == "api"


def test_wrapped_document_tidies_both_sides():
    raw = {
        "note": "prompt text",
        "prompt": {"2": {"class_type": "Note", "inputs": {}}},
        "workflow": {"nodes": [{"id": 2, "type": "Note"}, {"id": 1, "type": "Note"}], "links": []},
    }
    report = _tidy(raw)
    parsed = json.loads(report.text)
    assert list(parsed) == ["workflow", "prompt", "note"]
    assert [node["id"] for node in parsed["workflow"]["nodes"]] == [1, 2]
    assert list(parsed["prompt"]) == ["2"]
    assert report.format == "wrapped"


def test_nested_subgraph_is_tidied():
    raw = _ui(
        nodes=[
            {
                "id": 1,
                "type": "Note",
                "subgraph": {
                    "nodes": [{"id": 2, "type": "Note"}, {"id": 1, "type": "Note"}],
                    "links": [],
                },
            }
        ]
    )
    parsed = json.loads(_tidy(raw).text)
    nested = parsed["nodes"][0]["subgraph"]["nodes"]
    assert [node["id"] for node in nested] == [1, 2]


def test_preserves_a_non_ascii_prompt():
    raw = _ui(nodes=[{"id": 1, "type": "Note", "widgets_values": ["prompt text \u00e9"]}])
    text = _tidy(raw).text
    assert "prompt text é" in text
    assert "\\u00e9" not in text


def test_idempotent_and_trailing_newline():
    report = _tidy(_ui(extra={"ds": {"scale": 1.25}}, nodes=[{"id": 2, "type": "Note"}, {"id": 1, "type": "Note"}]))
    assert report.text.endswith("\n")
    assert "\r" not in report.text
    again = tidy_text(report.text, Options())
    assert again.text == report.text
    assert again.changed is False
    assert tidy_text(report.text.rstrip("\n"), Options()).changed is True


def test_crlf_input_is_changed():
    rendered = _tidy(_ui()).text
    assert tidy_text(rendered.replace("\n", "\r\n"), Options()).changed is True


def test_rejects_non_objects_arrays_and_unknown_documents():
    with pytest.raises(TidyError, match="JSON object"):
        tidy_text("[]", Options())
    with pytest.raises(TidyError, match="not a ComfyUI workflow"):
        tidy_text('{"hello": "prompt text"}', Options())


def test_invalid_json_does_not_echo_the_document():
    marker = "SENTINEL"
    with pytest.raises(TidyError) as caught:
        tidy_text("{ " + marker, Options())
    message = str(caught.value)
    assert marker not in message
    assert "line" in message


def test_preferred_key_order_on_the_workflow():
    parsed = json.loads(_tidy({"nodes": [{"id": 1, "type": "Note"}], "version": 0.4, "links": []}).text)
    assert list(parsed) == ["version", "nodes", "links"]
