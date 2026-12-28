"""Command line front end for DXF Lens."""

from __future__ import annotations

import argparse
import json
import sys

from . import DXFError, __version__, inspect_file


def _reference(ref: dict) -> str:
    handle = f" @{ref['handle']}" if ref["handle"] else ""
    return f"line {ref['line']}{handle} [{ref['layout']} / {ref['layer']}]"


def _text(report: dict) -> str:
    lines = [f"Entities: {report['entity_count']}", "Entity types:"]
    lines.extend(f"  {name}: {count}" for name, count in report["entity_types"].items())
    lines.append("Layers (top-level ENTITIES):")
    lines.extend(
        f"  {name}: {counts['total']}" for name, counts in report["layers"].items()
    )
    if report["unused_declared_layers"]:
        lines.append("Declared layers without top-level entities: " +
                     ", ".join(report["unused_declared_layers"]))
    lines.append("Layouts:")
    lines.extend(f"  {name}: {count}" for name, count in report["layouts"].items())
    lines.append(f"Findings: {report['finding_count']}")
    findings = report["findings"]
    for ref in findings["zero_length_lines"]:
        lines.append(f"  Zero-length LINE: {_reference(ref)}")
    for refs in findings["duplicate_line_groups"]:
        lines.append("  Duplicate planar LINE group:")
        lines.extend(f"    {_reference(ref)}" for ref in refs)
    for label, key in (("Invalid LINE", "invalid_lines"),
                       ("Invalid layer", "missing_layer_entities")):
        for ref in findings[key]:
            lines.append(f"  {label}: {_reference(ref)}: {ref['reason']}")
    lines.append(f"Non-XY-planar LINEs skipped for duplicate checks: "
                 f"{report['nonplanar_line_count']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="dxf-lens",
        description="Read-only inspection of top-level entities and simple LINE geometry in text DXF.",
    )
    parser.add_argument("drawing", help="path to an ASCII/text DXF file")
    parser.add_argument("--encoding", default="utf-8-sig",
                        help="text encoding (default: utf-8-sig; e.g. cp936)")
    parser.add_argument("--json", action="store_true", help="print a schema-versioned JSON report")
    parser.add_argument("--fail-on-findings", action="store_true",
                        help="exit 1 when any finding is present; file errors always exit 2")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = parser.parse_args(argv)
    try:
        report = inspect_file(args.drawing, encoding=args.encoding)
    except DXFError as exc:
        print(f"dxf-lens: {exc}", file=sys.stderr)
        return 2
    # ASCII JSON escapes permit legacy consoles to consume any Unicode layer name.
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        # Backslash-escape unrepresentable names on legacy code-page consoles.
        output = _text(report)
        encoding = sys.stdout.encoding or "utf-8"
        print(output.encode(encoding, errors="backslashreplace").decode(encoding))
    return int(args.fail_on_findings and report["finding_count"] > 0)
