"""List custom node classes and file names a workflow references."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files

from comfy_workflow_tidy import __version__
from comfy_workflow_tidy.tidy import (
    _is_api_prompt,
    _is_ui_workflow,
    parse_workflow,
    public_path,
)

# Widget fields, in the order ComfyUI stores widgets_values. Linked inputs are not widgets.
_WIDGET_FIELDS: dict[str, tuple[str, ...]] = {
    "CheckpointLoader": ("config_name", "ckpt_name"),
    "CheckpointLoaderSimple": ("ckpt_name",),
    "CLIPLoader": ("clip_name", "type", "device"),
    "CLIPVisionLoader": ("clip_name",),
    "ControlNetLoader": ("control_net_name",),
    "DiffControlNetLoader": ("control_net_name",),
    "DiffusersLoader": ("model_path",),
    "DualCLIPLoader": ("clip_name1", "clip_name2", "type", "device"),
    "GLIGENLoader": ("gligen_name",),
    "HypernetworkLoader": ("hypernetwork_name", "strength"),
    "ImageOnlyCheckpointLoader": ("ckpt_name",),
    "LatentUpscaleModelLoader": ("model_name",),
    "LoadAudio": ("audio",),
    "LoadImage": ("image",),
    "LoadImageMask": ("image", "channel"),
    "LoadImageOutput": ("image",),
    "LoadLatent": ("latent",),
    "LoadVideo": ("file",),
    "LoraLoader": ("lora_name", "strength_model", "strength_clip"),
    "LoraLoaderModelOnly": ("lora_name", "strength_model"),
    "PhotoMakerLoader": ("photomaker_model_name",),
    "QuadrupleCLIPLoader": ("clip_name1", "clip_name2", "clip_name3", "clip_name4", "type"),
    "StyleModelLoader": ("style_model_name",),
    "TripleCLIPLoader": ("clip_name1", "clip_name2", "clip_name3"),
    "UNETLoader": ("unet_name", "weight_dtype"),
    "UpscaleModelLoader": ("model_name",),
    "VAELoader": ("vae_name",),
    "unCLIPCheckpointLoader": ("ckpt_name",),
}

_FILE_KIND = {
    "ckpt_name": "model",
    "unet_name": "model",
    "clip_name": "model",
    "clip_name1": "model",
    "clip_name2": "model",
    "clip_name3": "model",
    "clip_name4": "model",
    "style_model_name": "model",
    "gligen_name": "model",
    "hypernetwork_name": "model",
    "photomaker_model_name": "model",
    "model_path": "model",
    "model_name": "model",
    "lora_name": "lora",
    "vae_name": "vae",
    "control_net_name": "controlnet",
    "config_name": "other",
    "image": "other",
    "audio": "other",
    "file": "other",
    "latent": "other",
}
_UPSCALERS = {"UpscaleModelLoader", "LatentUpscaleModelLoader"}
_KIND_ORDER = ("model", "lora", "vae", "upscaler", "controlnet", "other")
_KIND_LABEL = {
    "model": "model",
    "lora": "LoRA",
    "vae": "VAE",
    "upscaler": "upscaler",
    "controlnet": "ControlNet",
    "other": "other",
}
_SKIP = {"none", "default", "pixel_space"}
_FILE_EXT = re.compile(
    r"\.(?:safetensors|sft|ckpt|pt|pth|bin|onnx|gguf|pkl|pickle|png|jpe?g|webp|gif|bmp|"
    r"tiff?|mp4|webm|mov|avi|mkv|wav|mp3|flac|ogg|latent|json|yaml|yml|txt|csv|cube|"
    r"glb|gltf|obj|fbx|stl|ply|splat|spz)\Z",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class CustomNode:
    class_type: str
    node_id: str


@dataclass(frozen=True)
class FileUse:
    kind: str
    name: str
    node_id: str
    field: str


@dataclass(frozen=True)
class NeedsReport:
    format: str
    custom_nodes: tuple[CustomNode, ...]
    files: tuple[FileUse, ...]


def load_core_nodes() -> frozenset[str]:
    """Class names from core_nodes.txt. Blank and # lines are ignored. Trailing spaces stay."""

    return _load_core_nodes()


@lru_cache(maxsize=1)
def _load_core_nodes() -> frozenset[str]:
    text = files("comfy_workflow_tidy").joinpath("core_nodes.txt").read_text(encoding="utf-8")
    names: set[str] = set()
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        names.add(line.lstrip())
    return frozenset(names)


def needs_document(document: dict, fmt: str, core: frozenset[str] | None = None) -> NeedsReport:
    names = load_core_nodes() if core is None else core
    custom: list[CustomNode] = []
    found: list[FileUse] = []
    _walk(document, names, custom, found)
    custom.sort(key=lambda item: (item.class_type, _id_key(item.node_id)))
    found.sort(key=lambda item: (_KIND_ORDER.index(item.kind), item.name, _id_key(item.node_id), item.field))
    return NeedsReport(format=fmt, custom_nodes=tuple(custom), files=tuple(found))


def needs_text(text: str) -> NeedsReport:
    document, fmt = parse_workflow(text)
    return needs_document(document, fmt)


def render_needs(report: NeedsReport, style: str = "text") -> str:
    if style == "json":
        return _render_json(report)
    if style == "markdown":
        return _render_markdown(report)
    return _render_text(report)


def _walk(value: object, core: frozenset[str], custom: list[CustomNode], found: list[FileUse]) -> None:
    if isinstance(value, dict) and _is_ui_workflow(value):
        for node in value.get("nodes") or []:
            if isinstance(node, dict):
                _visit_ui(node, core, custom, found)
                for key, child in node.items():
                    if key != "widgets_values":
                        _walk(child, core, custom, found)
        for key, child in value.items():
            if key != "nodes":
                _walk(child, core, custom, found)
        return
    if isinstance(value, dict) and _is_api_prompt(value):
        for key, node in value.items():
            if isinstance(node, dict):
                _visit_api(str(key), node, core, custom, found)
        return
    if isinstance(value, dict):
        for child in value.values():
            _walk(child, core, custom, found)
    elif isinstance(value, list):
        for child in value:
            _walk(child, core, custom, found)


def _visit_ui(node: dict, core: frozenset[str], custom: list[CustomNode], found: list[FileUse]) -> None:
    class_type = node.get("type")
    if not isinstance(class_type, str) or not class_type:
        return
    node_id = _node_id(node.get("id"))
    shown = public_path(class_type)
    if class_type not in core:
        custom.append(CustomNode(shown, node_id))
    widgets = node.get("widgets_values")
    fields = _WIDGET_FIELDS.get(class_type)
    if isinstance(widgets, dict):
        for key, item in widgets.items():
            _consider(class_type, node_id, str(key), item, found, force=str(key) in _FILE_KIND)
        return
    if not isinstance(widgets, list):
        return
    for index, item in enumerate(widgets):
        field = fields[index] if fields and index < len(fields) else f"widgets_values[{index}]"
        force = field in _FILE_KIND
        _consider(class_type, node_id, field, item, found, force=force)


def _visit_api(node_id: str, node: dict, core: frozenset[str], custom: list[CustomNode], found: list[FileUse]) -> None:
    class_type = node.get("class_type")
    if not isinstance(class_type, str) or not class_type:
        return
    shown = public_path(class_type)
    if class_type not in core:
        custom.append(CustomNode(shown, node_id))
    inputs = node.get("inputs")
    if not isinstance(inputs, dict):
        return
    for key, item in inputs.items():
        _consider(class_type, node_id, str(key), item, found, force=str(key) in _FILE_KIND)


def _consider(
    class_type: str,
    node_id: str,
    field: str,
    value: object,
    found: list[FileUse],
    force: bool,
) -> None:
    if not isinstance(value, str):
        return
    if value.strip().lower() in _SKIP:
        return
    if not force and not _FILE_EXT.search(_basename(value)):
        return
    name = public_path(_basename(value))
    if not name:
        return
    kind = _kind_for(class_type, field)
    found.append(FileUse(kind, name, node_id, field))


def _kind_for(class_type: str, field: str) -> str:
    if field == "model_name" and class_type in _UPSCALERS:
        return "upscaler"
    return _FILE_KIND.get(field, "other")


def _basename(value: str) -> str:
    parts = [part for part in re.split(r"[\\/]+", value.strip()) if part]
    if not parts:
        return ""
    name = parts[-1]
    if name in {".", ".."}:
        return ""
    return name


def _node_id(value: object) -> str:
    if value is None:
        return "?"
    return str(value)


def _id_key(value: str) -> tuple[int, int, str]:
    if value.isdigit():
        return (0, int(value), value)
    return (1, 0, value)


def _render_text(report: NeedsReport) -> str:
    lines = [
        f"comfy-workflow-tidy {__version__}",
        f"Format: {report.format}",
        "",
        f"Custom nodes: {len(report.custom_nodes)}",
    ]
    grouped: dict[str, list[str]] = {}
    for item in report.custom_nodes:
        grouped.setdefault(item.class_type, []).append(item.node_id)
    for class_type, node_ids in grouped.items():
        lines.append(f"  {class_type}")
        for node_id in node_ids:
            lines.append(f"    node {node_id}")
    lines.append("")
    lines.append(f"Files: {len(report.files)}")
    by_kind: dict[str, dict[str, list[FileUse]]] = {}
    for item in report.files:
        by_kind.setdefault(item.kind, {}).setdefault(item.name, []).append(item)
    for kind in _KIND_ORDER:
        names = by_kind.get(kind)
        if not names:
            continue
        lines.append(f"  {_KIND_LABEL[kind]}")
        for name, uses in names.items():
            lines.append(f"    {name}")
            for use in uses:
                lines.append(f"      node {use.node_id}, {use.field}")
    lines.append("")
    return "\n".join(lines)


def _render_markdown(report: NeedsReport) -> str:
    lines = [
        "# Needs",
        "",
        f"Format: `{report.format}`",
        "",
        "## Custom nodes",
        "",
    ]
    if not report.custom_nodes:
        lines.append("None.")
        lines.append("")
    else:
        current = None
        for item in report.custom_nodes:
            if item.class_type != current:
                current = item.class_type
                lines.append(f"- `{item.class_type}`")
            lines.append(f"  - node {item.node_id}")
        lines.append("")
    lines.append("## Files")
    lines.append("")
    if not report.files:
        lines.append("None.")
        lines.append("")
    else:
        current_kind = None
        current_name = None
        for item in report.files:
            if item.kind != current_kind:
                if current_kind is not None:
                    lines.append("")
                current_kind = item.kind
                current_name = None
                lines.append(f"### {_KIND_LABEL[item.kind]}")
                lines.append("")
            if item.name != current_name:
                current_name = item.name
                lines.append(f"- `{item.name}`")
            lines.append(f"  - node {item.node_id}, `{item.field}`")
        lines.append("")
    return "\n".join(lines)


def _render_json(report: NeedsReport) -> str:
    payload = {
        "tool": "comfy-workflow-tidy",
        "version": __version__,
        "format": report.format,
        "custom_nodes": [
            {"class_type": item.class_type, "node_id": item.node_id} for item in report.custom_nodes
        ],
        "files": [
            {"kind": item.kind, "name": item.name, "node_id": item.node_id, "field": item.field}
            for item in report.files
        ],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
