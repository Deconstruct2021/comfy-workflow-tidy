"""Text and JSON summaries. Neither one includes removed workflow text."""

from __future__ import annotations

import json

from comfy_workflow_tidy import __version__
from comfy_workflow_tidy.tidy import (
    BLOB,
    CREDENTIAL,
    DANGLING,
    EMAIL,
    GEOMETRY,
    KIND_ORDER,
    ORPHAN,
    PATH,
    USERINFO,
    VIEWPORT,
    Report,
    public_path,
)

LABELS = {
    GEOMETRY: "Positions rounded",
    ORPHAN: "Orphan links removed",
    DANGLING: "Dangling link ids cleared",
    VIEWPORT: "Viewport state removed",
    PATH: "Paths reduced to a file name",
    EMAIL: "Emails redacted",
    CREDENTIAL: "Credentials redacted",
    USERINFO: "URL userinfo redacted",
    BLOB: "Embedded blobs redacted",
}
_SHARE_KINDS = (EMAIL, CREDENTIAL, USERINFO, BLOB)
_PATH_KINDS = {ORPHAN, DANGLING, VIEWPORT, PATH, EMAIL, CREDENTIAL, USERINFO, BLOB}


def render(report: Report, json_report: bool = False) -> str:
    if json_report:
        return _render_json(report)
    return _render_text(report)


def _counts(report: Report) -> dict[str, int]:
    tally = {kind: 0 for kind in KIND_ORDER}
    for finding in report.findings:
        tally[finding.kind] = tally.get(finding.kind, 0) + 1
    return tally


def _render_text(report: Report) -> str:
    lines = [
        f"comfy-workflow-tidy {__version__}",
        f"Format: {report.format}",
        f"Changed: {'yes' if report.changed else 'no'}",
        "",
    ]
    grouped: dict[str, list[str]] = {kind: [] for kind in KIND_ORDER}
    for finding in report.findings:
        grouped.setdefault(finding.kind, []).append(public_path(finding.path))
    for kind in KIND_ORDER:
        paths = grouped.get(kind) or []
        if not paths:
            continue
        lines.append(f"{LABELS.get(kind, kind)}: {len(paths)}")
        if kind in _PATH_KINDS:
            for item in paths:
                lines.append(f"  {item}")
    lines.append("")
    if report.share:
        total = sum(len(grouped.get(kind) or []) for kind in _SHARE_KINDS)
        if total == 0:
            lines.append("Share redaction found nothing.")
        else:
            lines.append("Removed text is not printed.")
    else:
        lines.append(
            "Share redaction is off. Pass --share to redact emails, credentials, URL userinfo, and embedded blobs."
        )
    lines.append("")
    return "\n".join(lines)


def _render_json(report: Report) -> str:
    payload = {
        "tool": "comfy-workflow-tidy",
        "version": __version__,
        "format": report.format,
        "changed": report.changed,
        "share": report.share,
        "counts": _counts(report),
        "findings": [
            {"kind": finding.kind, "path": public_path(finding.path)} for finding in report.findings
        ],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
