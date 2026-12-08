"""Command-line entry point."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

from comfy_workflow_tidy import __version__
from comfy_workflow_tidy.needs import needs_document, render_needs
from comfy_workflow_tidy.png import read_workflow_chunks, replace_workflow_chunks, sniff
from comfy_workflow_tidy.report import render
from comfy_workflow_tidy.tidy import Finding, Options, Report, TidyError, parse_workflow, tidy_text

USAGE_EXIT = 64
_CHUNK_ORDER = ("workflow", "prompt")


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        print(f"error: {message}", file=sys.stderr)
        raise SystemExit(USAGE_EXIT)


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="comfy-tidy",
        description=(
            "Rewrite a ComfyUI workflow so the same graph saves as the same bytes. "
            "Reads JSON, or a PNG with a workflow or prompt text chunk. "
            "Absolute paths become file names. Pass --share before publishing."
        ),
    )
    parser.add_argument("--version", action="version", version=f"comfy-workflow-tidy {__version__}")
    parser.add_argument("input", help="Workflow JSON or PNG file, or - to read stdin")
    parser.add_argument("-o", "--output", help="Write the tidied workflow JSON to this path")
    parser.add_argument("--in-place", action="store_true", help="Replace a JSON input file")
    parser.add_argument("--check", action="store_true", help="Exit 1 when the file would change. Write nothing")
    parser.add_argument(
        "--png-out",
        help="Write a PNG copy whose workflow and prompt chunks are the tidied text",
    )
    parser.add_argument(
        "--share",
        action="store_true",
        help="Also redact emails, credentials, URL userinfo, and embedded blobs",
    )
    parser.add_argument(
        "--keep-paths",
        action="store_true",
        help="Leave absolute paths unchanged. Ignored when --share is set",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_report",
        help="Write the summary as JSON on stderr. The workflow stays on stdout",
    )
    parser.add_argument("--quiet", action="store_true", help="Do not write the summary")
    return parser


def build_needs_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="comfy-tidy needs",
        description=(
            "List custom node class types and the file names a workflow references. "
            "File names are base names. The report does not include directories."
        ),
    )
    parser.add_argument("input", help="Workflow JSON or PNG file, or - to read stdin")
    style = parser.add_mutually_exclusive_group()
    style.add_argument("--json", action="store_true", help="Write the report as JSON")
    style.add_argument("--markdown", action="store_true", help="Write the report as Markdown")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "needs":
        return _needs_main(args[1:])
    if args and args[0] == "tidy":
        args = args[1:]
    return _tidy_main(args)


def _needs_main(argv: list[str]) -> int:
    parser = build_needs_parser()
    args = parser.parse_args(argv)
    style = "json" if args.json else "markdown" if args.markdown else "text"
    try:
        report = _needs_from_input(args.input)
    except TidyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return USAGE_EXIT
    sys.stdout.write(render_needs(report, style))
    return 0


def _tidy_main(argv: list[str]) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.check and (args.output or args.in_place or args.png_out):
        print("error: --check does not write a file", file=sys.stderr)
        return USAGE_EXIT
    if args.in_place and args.output:
        print("error: pass either --in-place or --output", file=sys.stderr)
        return USAGE_EXIT
    if args.in_place and args.input == "-":
        print("error: --in-place cannot read stdin", file=sys.stderr)
        return USAGE_EXIT
    if args.input != "-" and args.output and _same_path(args.output, args.input):
        print("error: refusing to write over the input. Pass --in-place to replace it.", file=sys.stderr)
        return USAGE_EXIT
    if args.input != "-" and args.png_out and _same_path(args.png_out, args.input):
        print("error: refusing to overwrite the input. Pass a different --png-out path.", file=sys.stderr)
        return USAGE_EXIT
    if args.output and args.png_out and _same_path(args.output, args.png_out):
        print("error: -o and --png-out are the same path", file=sys.stderr)
        return USAGE_EXIT
    try:
        loaded = _load(args.input)
        if args.in_place and loaded.kind == "png":
            raise TidyError("--in-place cannot replace a PNG. Write JSON with -o and a copy with --png-out.")
        if args.png_out and loaded.kind != "png":
            raise TidyError("--png-out needs a PNG input")
        report, cleaned = _tidy_loaded(loaded, Options(share=args.share, keep_paths=args.keep_paths))
    except TidyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return USAGE_EXIT
    if not args.check:
        try:
            _write_workflow(args, report.text)
            if args.png_out:
                png = replace_workflow_chunks(loaded.data, cleaned)
                _write_bytes(Path(args.png_out), png)
        except OSError as exc:
            print(f"error: {exc.strerror or 'could not write output'}", file=sys.stderr)
            return USAGE_EXIT
    if not args.quiet:
        sys.stderr.write(render(report, json_report=args.json_report))
    if args.check and report.changed:
        return 1
    return 0


class _Loaded:
    def __init__(self, data: bytes, kind: str, text: str, bom: bool, chunks: dict[str, str]) -> None:
        self.data = data
        self.kind = kind
        self.text = text
        self.bom = bom
        self.chunks = chunks


def _load(path_text: str) -> _Loaded:
    data = _read_bytes(path_text)
    kind = sniff(data)
    if kind == "webp":
        raise TidyError("WebP is not supported")
    if kind == "png":
        chunks = read_workflow_chunks(data)
        if not chunks:
            raise TidyError("PNG has no workflow or prompt text chunk")
        return _Loaded(data, "png", "", False, chunks)
    text, bom = _decode_text(data)
    return _Loaded(data, "text", text, bom, {})


def _needs_from_input(path_text: str):
    loaded = _load(path_text)
    if loaded.kind == "png":
        parts: dict[str, object] = {}
        for key in _CHUNK_ORDER:
            if key not in loaded.chunks:
                continue
            document, _fmt = parse_workflow(loaded.chunks[key].lstrip("\ufeff"))
            parts[key] = document
        if len(parts) == 1:
            only = next(iter(parts.values()))
            document, fmt = parse_workflow(json.dumps(only))
            return needs_document(document, fmt)
        document, fmt = parse_workflow(json.dumps(parts))
        return needs_document(document, fmt)
    document, fmt = parse_workflow(loaded.text)
    return needs_document(document, fmt)


def _tidy_loaded(loaded: _Loaded, options: Options) -> tuple[Report, dict[str, str]]:
    if loaded.kind != "png":
        report = tidy_text(loaded.text, options)
        if loaded.bom and not report.changed:
            report = replace(report, changed=True)
        return report, {}
    present = [key for key in _CHUNK_ORDER if key in loaded.chunks]
    cleaned: dict[str, str] = {}
    reports: list[tuple[str, Report]] = []
    for key in present:
        report = tidy_text(loaded.chunks[key].lstrip("\ufeff"), options)
        cleaned[key] = report.text
        reports.append((key, report))
    if len(reports) == 1:
        return reports[0][1], cleaned
    findings: list[Finding] = []
    changed = False
    body: dict[str, object] = {}
    for key, report in reports:
        changed = changed or report.changed
        body[key] = json.loads(report.text)
        findings.extend(_prefix_findings(key, report.findings))
    text = json.dumps(body, indent=2, ensure_ascii=False) + "\n"
    merged = Report(format="wrapped", changed=changed, findings=tuple(findings), text=text, share=options.share)
    return merged, cleaned


def _prefix_findings(key: str, findings: tuple[Finding, ...]) -> list[Finding]:
    prefixed: list[Finding] = []
    for finding in findings:
        path = finding.path
        if path == "$":
            path = f"$.{key}"
        elif path.startswith("$"):
            path = f"$.{key}{path[1:]}"
        else:
            path = f"$.{key}.{path}"
        prefixed.append(Finding(finding.kind, path))
    return prefixed


def _read_bytes(path_text: str) -> bytes:
    if path_text == "-":
        buffer = getattr(sys.stdin, "buffer", None)
        if buffer is None:
            return sys.stdin.read().encode("utf-8")
        return buffer.read()
    path = Path(path_text)
    if not path.exists():
        raise TidyError("path not found")
    if not path.is_file():
        raise TidyError("path is not a file")
    try:
        return path.read_bytes()
    except OSError as exc:
        raise TidyError(exc.strerror or "could not read input") from exc


def _decode_text(data: bytes) -> tuple[str, bool]:
    bom = data.startswith(b"\xef\xbb\xbf")
    try:
        return data.decode("utf-8-sig"), bom
    except UnicodeError as exc:
        raise TidyError("input is not UTF-8 text") from exc


def _same_path(left: str, right: str) -> bool:
    return Path(left).resolve() == Path(right).resolve()


def _write_workflow(args: argparse.Namespace, text: str) -> None:
    if args.in_place:
        _write_text(Path(args.input), text)
        return
    if args.output:
        _write_text(Path(args.output), text)
        return
    sys.stdout.write(text)


def _write_text(path: Path, text: str) -> None:
    _write_bytes_raw(path, text.encode("utf-8"), binary=False, text=text)


def _write_bytes(path: Path, data: bytes) -> None:
    _write_bytes_raw(path, data, binary=True, text=None)


def _write_bytes_raw(path: Path, data: bytes, binary: bool, text: str | None) -> None:
    fd, name = tempfile.mkstemp(prefix=".comfy-tidy-", suffix=".tmp", dir=path.parent)
    try:
        if binary:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
        else:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text or "")
        os.replace(name, path)
    except Exception:
        try:
            os.unlink(name)
        except OSError:
            pass
        raise


if __name__ == "__main__":
    raise SystemExit(main())
