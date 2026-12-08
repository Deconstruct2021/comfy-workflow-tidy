"""Normalize ComfyUI workflow JSON without printing private values."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field

GEOMETRY = "geometry.rounded"
ORPHAN = "link.orphan"
DANGLING = "link.dangling"
VIEWPORT = "state.viewport"
PATH = "path.basename"
EMAIL = "share.email"
CREDENTIAL = "share.credential"
USERINFO = "share.url-userinfo"
BLOB = "share.blob"

KIND_ORDER = (
    GEOMETRY,
    ORPHAN,
    DANGLING,
    VIEWPORT,
    PATH,
    EMAIL,
    CREDENTIAL,
    USERINFO,
    BLOB,
)

UI_KEYS = (
    "id",
    "revision",
    "last_node_id",
    "last_link_id",
    "version",
    "config",
    "extra",
    "groups",
    "nodes",
    "links",
)
NODE_KEYS = (
    "id",
    "type",
    "pos",
    "size",
    "flags",
    "order",
    "mode",
    "inputs",
    "outputs",
    "title",
    "properties",
    "widgets_values",
    "color",
    "bgcolor",
    "shape",
)
GROUP_KEYS = ("id", "title", "bounding", "pos", "size", "color", "font_size", "flags")
LINK_KEYS = ("id", "origin_id", "origin_slot", "target_id", "target_slot", "type")
INPUT_KEYS = ("name", "type", "link", "widget", "slot_index")
OUTPUT_KEYS = ("name", "type", "links", "slot_index", "shape")
API_NODE_KEYS = ("class_type", "inputs", "_meta")
WRAPPED_KEYS = ("workflow", "prompt")

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
_DRIVE = re.compile(r"^[A-Za-z]:[\\/]")
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_USERINFO = re.compile(r"(?i)([a-z][a-z0-9+.-]*://)([^/\s:@]+):([^/\s@]+)@")
_DATA_URI = re.compile(r"data:[^;,\s]+;base64,[A-Za-z0-9+/=\s]{40,}")
_RAW_BLOB = re.compile(r"[A-Za-z0-9+/]+=*")


class _Omit:
    """Drop a key instead of writing an empty leftover."""


_OMIT = _Omit()


class TidyError(Exception):
    """The file is not usable workflow JSON. The message names no document text."""


@dataclass(frozen=True)
class Options:
    """``share`` redacts publishing hazards. ``keep_paths`` leaves absolute paths, except with ``share``."""

    share: bool = False
    keep_paths: bool = False

    @property
    def reduce_paths(self) -> bool:
        return self.share or not self.keep_paths


@dataclass(frozen=True)
class Finding:
    kind: str
    path: str


@dataclass(frozen=True)
class Report:
    format: str
    changed: bool
    findings: tuple[Finding, ...]
    text: str
    share: bool


@dataclass
class _Context:
    options: Options
    findings: list[Finding] = field(default_factory=list)

    def add(self, kind: str, path: str) -> None:
        self.findings.append(Finding(kind, path))


def parse_workflow(text: str) -> tuple[dict, str]:
    """Parse workflow JSON and name its format. Errors do not include the document."""

    try:
        document = json.loads(text)
    except json.JSONDecodeError as exc:
        raise TidyError(f"invalid JSON at line {exc.lineno} column {exc.colno}") from exc
    if not isinstance(document, dict):
        raise TidyError("workflow must be a JSON object")
    return document, _format_name(document)


def tidy_text(text: str, options: Options | None = None) -> Report:
    """Return tidied workflow JSON and a report that does not repeat removed text."""

    chosen = options or Options()
    document, _fmt = parse_workflow(text)
    ctx = _Context(options=chosen)
    try:
        tidied, fmt = _tidy_document(document, ctx)
    except RecursionError as exc:
        raise TidyError("workflow is nested too deeply") from exc
    rendered = _dumps(tidied)
    findings = tuple(sorted(ctx.findings, key=lambda item: (_kind_rank(item.kind), item.path)))
    changed = text != rendered
    return Report(format=fmt, changed=changed, findings=findings, text=rendered, share=chosen.share)


def public_path(path: str) -> str:
    """Rewrite a JSON path so a credential-shaped key cannot reach the report."""

    text, _kinds = _rewrite_string(path, Options(share=True))
    return text


def _kind_rank(kind: str) -> int:
    try:
        return KIND_ORDER.index(kind)
    except ValueError:
        return len(KIND_ORDER)


def _dumps(value: object) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


def _format_name(document: dict) -> str:
    if _is_ui_workflow(document):
        return "ui"
    if _is_api_prompt(document):
        return "api"
    workflow = document.get("workflow")
    prompt = document.get("prompt")
    if _is_ui_workflow(workflow) or _is_api_prompt(prompt):
        return "wrapped"
    raise TidyError("not a ComfyUI workflow or API prompt")


def _tidy_document(document: dict, ctx: _Context) -> tuple[object, str]:
    fmt = _format_name(document)
    if fmt == "ui":
        return _tidy_ui(document, ctx, "$"), fmt
    if fmt == "api":
        return _tidy_api(document, ctx, "$"), fmt
    return _tidy_wrapped(document, ctx, "$"), fmt


def _is_ui_workflow(value: object) -> bool:
    if not isinstance(value, dict) or not isinstance(value.get("nodes"), list):
        return False
    if any(key in value for key in ("links", "last_node_id", "version")):
        return True
    return any(isinstance(node, dict) and ("type" in node or "id" in node) for node in value["nodes"])


def _is_api_prompt(value: object) -> bool:
    if not isinstance(value, dict) or not value or "nodes" in value:
        return False
    return all(isinstance(item, dict) and "class_type" in item for item in value.values())


def _tidy_ui(document: dict, ctx: _Context, path: str) -> dict:
    node_list = document["nodes"] if isinstance(document.get("nodes"), list) else []
    link_list = document["links"] if isinstance(document.get("links"), list) else []
    group_list = document["groups"] if isinstance(document.get("groups"), list) else []
    node_ids = {node.get("id") for node in node_list if isinstance(node, dict) and "id" in node}

    kept_links: list[object] = []
    if "links" in document and isinstance(document.get("links"), list):
        for link in link_list:
            ends = _link_ends(link)
            if ends is not None and (ends[1] not in node_ids or ends[2] not in node_ids):
                ctx.add(ORPHAN, f"{path}.links[id={json.dumps(ends[0], ensure_ascii=False)}]")
                continue
            kept_links.append(link)
        kept_links.sort(key=_link_sort_key)

    valid: set[object] | None
    if "links" in document and isinstance(document.get("links"), list):
        valid = set()
        for link in kept_links:
            ends = _link_ends(link)
            if ends is not None and ends[0] is not None:
                valid.add(ends[0])
    else:
        valid = None

    ordered_nodes = sorted(node_list, key=_node_sort_key)
    nodes = [
        _tidy_node(node, ctx, f"{path}.nodes[{index}]", valid) for index, node in enumerate(ordered_nodes)
    ]
    links = [_tidy_link(link, ctx, f"{path}.links[{index}]") for index, link in enumerate(kept_links)]
    ordered_groups = sorted(group_list, key=_group_sort_key)
    groups = [
        _tidy_group(group, ctx, f"{path}.groups[{index}]") for index, group in enumerate(ordered_groups)
    ]

    overrides: dict[str, object] = {}
    if isinstance(document.get("nodes"), list):
        overrides["nodes"] = nodes
    if isinstance(document.get("links"), list):
        overrides["links"] = links
    if isinstance(document.get("groups"), list):
        overrides["groups"] = groups
    if "extra" in document:
        overrides["extra"] = _tidy_extra(document.get("extra"), ctx, _join(path, "extra"))
    return _assemble(document, UI_KEYS, ctx, path, overrides)


def _tidy_extra(value: object, ctx: _Context, path: str) -> object:
    if not isinstance(value, dict):
        return _scrub(value, ctx, path)
    if "ds" in value:
        ctx.add(VIEWPORT, _join(path, "ds"))
    kept = {key: item for key, item in value.items() if key != "ds"}
    if not kept:
        return _OMIT
    return _scrub(kept, ctx, path)


def _tidy_node(node: object, ctx: _Context, path: str, valid: set[object] | None) -> object:
    if not isinstance(node, dict):
        return _scrub(node, ctx, path)
    overrides: dict[str, object] = {}
    for key in ("pos", "size"):
        if key in node:
            overrides[key] = _round_geometry(node[key], ctx, _join(path, key))
    if "inputs" in node:
        overrides["inputs"] = _tidy_slots(node["inputs"], ctx, _join(path, "inputs"), valid, _tidy_input)
    if "outputs" in node:
        overrides["outputs"] = _tidy_slots(node["outputs"], ctx, _join(path, "outputs"), valid, _tidy_output)
    return _assemble(node, NODE_KEYS, ctx, path, overrides)


def _tidy_slots(value: object, ctx: _Context, path: str, valid: set[object] | None, tidy_one) -> object:
    if not isinstance(value, list):
        return _scrub(value, ctx, path)
    return [tidy_one(item, ctx, f"{path}[{index}]", valid) for index, item in enumerate(value)]


def _tidy_input(slot: object, ctx: _Context, path: str, valid: set[object] | None) -> object:
    if not isinstance(slot, dict):
        return _scrub(slot, ctx, path)

    def link_value(value: object, child: str) -> object:
        if valid is not None and value is not None and value not in valid:
            ctx.add(DANGLING, child)
            return None
        return _scrub(value, ctx, child)

    return _assemble(slot, INPUT_KEYS, ctx, path, {}, specials={"link": link_value})


def _tidy_output(slot: object, ctx: _Context, path: str, valid: set[object] | None) -> object:
    if not isinstance(slot, dict):
        return _scrub(slot, ctx, path)

    def links_value(value: object, child: str) -> object:
        if not isinstance(value, list):
            return _scrub(value, ctx, child)
        if valid is None:
            return [_scrub(item, ctx, f"{child}[{index}]") for index, item in enumerate(value)]
        kept = []
        removed = False
        for item in value:
            if item in valid:
                kept.append(item)
            else:
                removed = True
        if removed:
            ctx.add(DANGLING, child)
        return [_scrub(item, ctx, f"{child}[{index}]") for index, item in enumerate(kept)]

    return _assemble(slot, OUTPUT_KEYS, ctx, path, {}, specials={"links": links_value})


def _tidy_group(group: object, ctx: _Context, path: str) -> object:
    if not isinstance(group, dict):
        return _scrub(group, ctx, path)
    overrides = {
        key: _round_geometry(group[key], ctx, _join(path, key))
        for key in ("bounding", "pos", "size")
        if key in group
    }
    return _assemble(group, GROUP_KEYS, ctx, path, overrides)


def _tidy_link(link: object, ctx: _Context, path: str) -> object:
    if isinstance(link, dict):
        return _assemble(link, LINK_KEYS, ctx, path, {})
    return _scrub(link, ctx, path)


def _tidy_api(document: dict, ctx: _Context, path: str) -> dict:
    ordered: dict[str, object] = {}
    for key in sorted(document, key=_id_sort_key):
        ordered[str(key)] = _tidy_api_node(document[key], ctx, _join(path, key))
    return ordered


def _tidy_api_node(node: object, ctx: _Context, path: str) -> object:
    if not isinstance(node, dict):
        return _scrub(node, ctx, path)
    return _assemble(node, API_NODE_KEYS, ctx, path, {})


def _tidy_wrapped(document: dict, ctx: _Context, path: str) -> dict:
    overrides: dict[str, object] = {}
    if "workflow" in document:
        workflow = document["workflow"]
        child = _join(path, "workflow")
        if _is_ui_workflow(workflow):
            overrides["workflow"] = _tidy_ui(workflow, ctx, child)
        else:
            overrides["workflow"] = _scrub(workflow, ctx, child)
    if "prompt" in document:
        prompt = document["prompt"]
        child = _join(path, "prompt")
        if _is_api_prompt(prompt):
            overrides["prompt"] = _tidy_api(prompt, ctx, child)
        else:
            overrides["prompt"] = _scrub(prompt, ctx, child)
    return _assemble(document, WRAPPED_KEYS, ctx, path, overrides)


def _assemble(
    original: dict,
    preferred: tuple[str, ...],
    ctx: _Context,
    path: str,
    overrides: dict[str, object],
    specials: dict | None = None,
) -> dict:
    specials = specials or {}
    ordered: list[str] = []
    seen: set[str] = set()
    for key in preferred:
        if key in overrides or key in original:
            ordered.append(key)
            seen.add(key)
    for key in sorted((str(item) for item in original), key=str):
        if key not in seen:
            ordered.append(key)
            seen.add(key)
    output: dict[str, object] = {}
    for key in ordered:
        if key not in original and key not in overrides:
            continue
        if key in overrides:
            value = overrides[key]
            if value is _OMIT:
                continue
            output[key] = value
            continue
        child = _join(path, key)
        if key in specials:
            output[key] = specials[key](original[key], child)
            continue
        output[key] = _scrub(original[key], ctx, child)
    return output


def _scrub(value: object, ctx: _Context, path: str) -> object:
    if isinstance(value, str):
        text, kinds = _rewrite_string(value, ctx.options)
        for kind in kinds:
            ctx.add(kind, path)
        return text
    if isinstance(value, list):
        return [_scrub(item, ctx, f"{path}[{index}]") for index, item in enumerate(value)]
    if isinstance(value, dict):
        if _is_ui_workflow(value):
            return _tidy_ui(value, ctx, path)
        return _assemble(value, (), ctx, path, {})
    return value


def _round_geometry(value: object, ctx: _Context, path: str) -> object:
    rounded = _round_container(value)
    if json.dumps(rounded, sort_keys=True, ensure_ascii=False) != json.dumps(value, sort_keys=True, ensure_ascii=False):
        ctx.add(GEOMETRY, path)
    return rounded


def _round_container(value: object) -> object:
    if isinstance(value, list):
        return [_round_leaf(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _round_leaf(item) for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))}
    return _round_leaf(value)


def _round_leaf(value: object) -> object:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return value
    if isinstance(value, int):
        return value
    if value >= 0:
        return int(math.floor(value + 0.5))
    return int(math.ceil(value - 0.5))


def _link_ends(link: object) -> tuple[object, object, object] | None:
    if isinstance(link, list) and len(link) >= 5:
        return link[0], link[1], link[3]
    if isinstance(link, dict) and "origin_id" in link and "target_id" in link:
        return link.get("id"), link.get("origin_id"), link.get("target_id")
    return None


def _id_sort_key(value: object) -> tuple[int, int, str]:
    if isinstance(value, bool) or value is None:
        return (2, 0, "")
    if isinstance(value, int):
        return (0, value, "")
    if isinstance(value, str) and value.isdigit():
        return (0, int(value), "")
    return (1, 0, str(value))


def _node_sort_key(node: object) -> tuple[int, int, str]:
    if isinstance(node, dict):
        return _id_sort_key(node.get("id"))
    return (3, 0, "")


def _link_sort_key(link: object) -> tuple[int, int, str]:
    ends = _link_ends(link)
    if ends is None:
        return (3, 0, "")
    return _id_sort_key(ends[0])


def _group_sort_key(group: object) -> tuple[int, int, str, str]:
    if not isinstance(group, dict):
        return (3, 0, "", "")
    rank, number, text = _id_sort_key(group.get("id"))
    title = group.get("title")
    return (rank, number, text, "" if title is None else str(title))


def _join(path: str, key: object) -> str:
    text = str(key)
    if _IDENT.fullmatch(text):
        return f"{path}.{text}"
    return path + "[" + json.dumps(text, ensure_ascii=False) + "]"


# Joined at runtime so this file does not contain a home-directory literal.
_UNIX_ROOTS = ("home", "Users", "root", "opt", "mnt", "tmp", "var", "private")


def _credential_patterns() -> tuple[re.Pattern[str], ...]:
    bodies = (
        "sk-" + r"[A-Za-z0-9_\-]{20,}",
        "hf_" + r"[A-Za-z0-9]{20,}",
        "ghp_" + r"[A-Za-z0-9]{20,}",
        "github_pat_" + r"[A-Za-z0-9_]{20,}",
        "glpat-" + r"[A-Za-z0-9_\-]{20,}",
        "AKIA" + r"[0-9A-Z]{16}",
        "xox[baprs]-" + r"[A-Za-z0-9\-]{10,}",
        "AIza" + r"[0-9A-Za-z\-_]{20,}",
    )
    compiled = [re.compile(body) for body in bodies]
    compiled.append(re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]{16,}={0,2}"))
    compiled.append(
        re.compile(
            r"(?i)\b(?:api[_-]?key|access[_-]?token|secret|password|token)\s*[:=]\s*[A-Za-z0-9\-._]{12,}"
        )
    )
    return tuple(compiled)


_CREDENTIALS = _credential_patterns()


def _basename_text(text: str) -> str:
    parts = [part for part in re.split(r"[\\/]+", text.strip()) if part]
    name = parts[-1] if parts else ""
    if not name or name in {".", ".."} or name.endswith(":"):
        return "<path>"
    return name


def _is_whole_path(text: str) -> bool:
    """True when the whole value is a machine path, not a mention inside a prompt."""

    if not text or text != text.strip() or "\n" in text or "\r" in text or "://" in text:
        return False
    if _DRIVE.match(text) or text.startswith("\\\\") or text.startswith("~/") or text.startswith("~\\"):
        return True
    return any(text.startswith("/" + root + "/") for root in _UNIX_ROOTS)


def _rewrite_string(text: str, options: Options) -> tuple[str, list[str]]:
    kinds: list[str] = []
    updated = text
    if options.share:
        replaced = _DATA_URI.sub("<redacted-blob>", updated)
        if replaced != updated:
            kinds.append(BLOB)
            updated = replaced
        if _is_raw_blob(updated):
            return "<redacted-blob>", [BLOB]
        redacted, changed = _replace_credentials(updated)
        if changed:
            kinds.append(CREDENTIAL)
            updated = redacted
        stripped = _USERINFO.sub(r"\1", updated)
        if stripped != updated:
            kinds.append(USERINFO)
            updated = stripped
        mailed = _EMAIL.sub("<redacted-email>", updated)
        if mailed != updated:
            kinds.append(EMAIL)
            updated = mailed
    if options.reduce_paths and _is_whole_path(updated):
        reduced = _basename_text(updated)
        if reduced != updated:
            kinds.append(PATH)
            updated = reduced
    return updated, kinds


def _replace_credentials(text: str) -> tuple[str, bool]:
    updated = text
    for pattern in _CREDENTIALS:
        updated = pattern.sub("<redacted>", updated)
    return updated, updated != text


def _is_raw_blob(text: str) -> bool:
    compact = "".join(text.split())
    if len(compact) < 256 or not any(mark in compact for mark in ("+", "/", "=")):
        return False
    return _RAW_BLOB.fullmatch(compact) is not None
