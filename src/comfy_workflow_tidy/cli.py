"""Command-line entry point."""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

from comfy_workflow_tidy import __version__
from comfy_workflow_tidy.report import render
from comfy_workflow_tidy.tidy import Options, TidyError, tidy_text

USAGE_EXIT = 64


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        print(f"error: {message}", file=sys.stderr)
        raise SystemExit(USAGE_EXIT)


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="comfy-tidy",
        description=(
            "Rewrite a ComfyUI workflow JSON file so the same graph saves as the same bytes. "
            "Absolute paths become file names. Pass --share before publishing."
        ),
    )
    parser.add_argument("--version", action="version", version=f"comfy-workflow-tidy {__version__}")
    parser.add_argument("input", help="Workflow JSON file, or - to read stdin")
    parser.add_argument("-o", "--output", help="Write the tidied workflow to this path")
    parser.add_argument("--in-place", action="store_true", help="Replace the input file")
    parser.add_argument("--check", action="store_true", help="Exit 1 when the file would change. Write nothing")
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


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.check and (args.output or args.in_place):
        print("error: --check does not write a file", file=sys.stderr)
        return USAGE_EXIT
    if args.in_place and args.output:
        print("error: pass either --in-place or --output", file=sys.stderr)
        return USAGE_EXIT
    if args.in_place and args.input == "-":
        print("error: --in-place cannot read stdin", file=sys.stderr)
        return USAGE_EXIT
    try:
        raw, bom = _read_input(args.input)
        report = tidy_text(raw, Options(share=args.share, keep_paths=args.keep_paths))
    except TidyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return USAGE_EXIT
    if bom and not report.changed:
        report = replace(report, changed=True)
    if not args.check:
        try:
            _write_workflow(args, report.text)
        except OSError as exc:
            print(f"error: {exc.strerror or 'could not write output'}", file=sys.stderr)
            return USAGE_EXIT
    if not args.quiet:
        sys.stderr.write(render(report, json_report=args.json_report))
    if args.check and report.changed:
        return 1
    return 0


def _read_input(path_text: str) -> tuple[str, bool]:
    if path_text == "-":
        text = sys.stdin.read()
        if text.startswith("\ufeff"):
            return text[1:], True
        return text, False
    path = Path(path_text)
    if not path.exists():
        raise TidyError("path not found")
    if not path.is_file():
        raise TidyError("path is not a file")
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise TidyError(exc.strerror or "could not read input") from exc
    try:
        text = data.decode("utf-8-sig")
    except UnicodeError as exc:
        raise TidyError("input is not UTF-8 text") from exc
    return text, data.startswith(b"\xef\xbb\xbf")


def _write_workflow(args: argparse.Namespace, text: str) -> None:
    if args.in_place:
        _write_text(Path(args.input), text)
        return
    if args.output:
        _write_text(Path(args.output), text)
        return
    sys.stdout.write(text)


def _write_text(path: Path, text: str) -> None:
    fd, name = tempfile.mkstemp(prefix=".comfy-tidy-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(name, path)
    except Exception:
        try:
            os.unlink(name)
        except OSError:
            pass
        raise


if __name__ == "__main__":
    raise SystemExit(main())
