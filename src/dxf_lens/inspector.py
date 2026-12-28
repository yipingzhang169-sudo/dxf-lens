"""Small, intentionally limited streaming parser for ASCII/text DXF files."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re
from typing import Iterator, TextIO


class DXFError(ValueError):
    """A file cannot be read as a structurally valid text DXF."""


@dataclass(frozen=True)
class Group:
    code: int
    value: str
    line: int


@dataclass(frozen=True)
class Record:
    kind: str
    line: int
    groups: tuple[Group, ...]

    def values(self, code: int) -> list[str]:
        return [group.value for group in self.groups if group.code == code]


def _groups(stream: TextIO) -> Iterator[Group]:
    """Read two-line group-code/value pairs and skip DXF comment groups."""
    line_no = 0
    while True:
        raw_code = stream.readline()
        if not raw_code:
            break
        line_no += 1
        if not raw_code.strip():
            # Some exporters add blank lines at the very end of a file.
            if any(line.strip() for line in stream):
                raise DXFError(f"blank group code at line {line_no}")
            break
        try:
            token = raw_code.strip()
            if not re.fullmatch(r"[0-9]+", token):
                raise ValueError("group code must contain decimal digits")
            code = int(token)
        except ValueError as exc:
            raise DXFError(f"invalid group code at line {line_no}") from exc
        if not 0 <= code <= 1071:
            raise DXFError(f"group code out of range at line {line_no}")
        raw_value = stream.readline()
        if not raw_value:
            raise DXFError(f"missing value after group code at line {line_no}")
        if "\x00" in raw_code or "\x00" in raw_value:
            raise DXFError(f"NUL byte in text DXF near line {line_no}")
        if code != 999:
            # Normalize surrounding whitespace used as export padding.
            yield Group(code, raw_value.rstrip("\r\n").strip(), line_no)
        line_no += 1


def _records(stream: TextIO) -> Iterator[Record]:
    """Group text pairs by structural markers or entity type (group code 0)."""
    marker: Group | None = None
    groups: list[Group] = []
    for group in _groups(stream):
        if group.code == 0:
            if marker:
                yield Record(marker.value.upper(), marker.line, tuple(groups))
            marker, groups = group, []
            if not marker.value:
                raise DXFError(f"empty record type at line {marker.line}")
        elif marker is None:
            raise DXFError(f"expected group code 0 at line {group.line}")
        else:
            groups.append(group)
    if marker:
        yield Record(marker.value.upper(), marker.line, tuple(groups))


def _single(record: Record, code: int, *, default: str | None = None) -> str:
    values = record.values(code)
    if len(values) > 1:
        raise ValueError(f"repeated group code {code}")
    if not values:
        if default is None:
            raise ValueError(f"missing group code {code}")
        return default
    if not values[0]:
        raise ValueError(f"empty group code {code}")
    return values[0]


_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


def _coordinate(record: Record, code: int, *, default: str | None = None) -> Decimal:
    value = _single(record, code, default=default)
    try:
        coord = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"invalid LINE coordinate (group {code})") from exc
    if not coord.is_finite():
        raise ValueError(f"non-finite LINE coordinate (group {code})")
    if not _NUMBER.fullmatch(value):
        raise ValueError(f"invalid LINE coordinate syntax (group {code})")
    return coord


def _point(record: Record, x_code: int) -> tuple[Decimal, Decimal, Decimal]:
    # Group codes 30 and 31 are optional for the z coordinate.
    return (
        _coordinate(record, x_code),
        _coordinate(record, x_code + 10),
        _coordinate(record, x_code + 20, default="0"),
    )

def _layout(record: Record) -> str:
    values = record.values(410)
    if values and values[0]:
        return values[0]
    return "(unnamed paper space)" if record.values(67) == ["1"] else "Model"


def _entity_ref(record: Record, layer: str, layout: str) -> dict[str, object]:
    handles = record.values(5)
    return {
        "line": record.line,
        "handle": handles[0] if handles else None,
        "layer": layer,
        "layout": layout,
    }


class _Inspector:
    def __init__(self) -> None:
        self.entity_types: Counter[str] = Counter()
        self.layers: dict[str, Counter[str]] = defaultdict(Counter)
        self.declared_layers: set[str] = set()
        self.layouts: Counter[str] = Counter()
        self.zero_length_lines: list[dict[str, object]] = []
        self.invalid_lines: list[dict[str, object]] = []
        self.missing_layer_entities: list[dict[str, object]] = []
        self.planar_lines: dict[tuple, list[dict[str, object]]] = defaultdict(list)
        self.nonplanar_line_count = 0

    def entity(self, record: Record) -> None:
        layer_values = record.values(8)
        layer = layer_values[0] if layer_values and layer_values[0] else "(missing)"
        layout = _layout(record)
        ref = _entity_ref(record, layer, layout)
        self.entity_types[record.kind] += 1
        self.layers[layer][record.kind] += 1
        self.layouts[layout] += 1
        if not layer_values or len(layer_values) > 1 or not layer_values[0]:
            self.missing_layer_entities.append(
                {**ref, "type": record.kind, "reason": "missing, empty, or repeated layer"}
            )
        if record.kind != "LINE":
            return
        try:
            start, end = _point(record, 10), _point(record, 11)
        except ValueError as exc:
            self.invalid_lines.append({**ref, "reason": str(exc)})
            return
        if start == end:
            self.zero_length_lines.append(ref)
            return
        if start[2] != end[2]:
            self.nonplanar_line_count += 1
            return

        # Compare exact Decimal coordinates, in a canonical endpoint order.
        # Include the layout, but intentionally compare across layers.
        key = (layout.casefold(), *sorted((start, end)))
        self.planar_lines[key].append(ref)

    def report(self) -> dict[str, object]:
        layers = {
            layer: {"total": sum(counts.values()), "entity_types": dict(sorted(counts.items()))}
            for layer, counts in sorted(self.layers.items())
        }
        used_layers = {layer.casefold() for layer in self.layers}
        duplicate_groups = [
            refs for refs in self.planar_lines.values() if len(refs) > 1
        ]
        findings = {
            "zero_length_lines": self.zero_length_lines,
            "duplicate_line_groups": duplicate_groups,
            "invalid_lines": self.invalid_lines,
            "missing_layer_entities": self.missing_layer_entities,
        }
        return {
            "schema_version": 1,
            "entity_count": sum(self.entity_types.values()),
            "entity_types": dict(sorted(self.entity_types.items())),
            "layers": layers,
            "layouts": dict(sorted(self.layouts.items())),
            "declared_layers": sorted(self.declared_layers),
            "unused_declared_layers": sorted(
                layer for layer in self.declared_layers if layer.casefold() not in used_layers
            ),
            "nonplanar_line_count": self.nonplanar_line_count,
            "findings": findings,
            "finding_count": sum(len(items) for items in findings.values()),
        }


def _inspect_stream(stream: TextIO) -> dict[str, object]:
    inspector = _Inspector()
    section: str | None = None
    entities_found = False
    eof = False
    for record in _records(stream):
        if eof:
            raise DXFError(f"unexpected record after EOF at line {record.line}")
        if record.kind == "SECTION":
            if section is not None:
                raise DXFError(f"nested SECTION at line {record.line}")
            if not record.groups or record.groups[0].code != 2:
                raise DXFError(f"missing section name at line {record.line}")
            section = record.groups[0].value.upper()
            if not section:
                raise DXFError(f"empty section name at line {record.line}")
            if section == "ENTITIES":
                if entities_found:
                    raise DXFError("multiple ENTITIES sections are not supported")
                entities_found = True
        elif record.kind == "ENDSEC":
            if section is None:
                raise DXFError(f"ENDSEC outside section at line {record.line}")
            if record.groups:
                raise DXFError(f"unexpected data after ENDSEC at line {record.line}")
            section = None
        elif record.kind == "EOF":
            if section is not None:
                raise DXFError(f"EOF inside {section} section at line {record.line}")
            if record.groups:
                raise DXFError(f"unexpected data after EOF at line {record.line}")
            eof = True
        elif section is None:
            raise DXFError(f"record outside section at line {record.line}")
        elif section == "ENTITIES":
            inspector.entity(record)
        elif section == "TABLES" and record.kind == "LAYER":
            try:
                inspector.declared_layers.add(_single(record, 2))
            except ValueError as exc:
                raise DXFError(f"invalid LAYER record at line {record.line}: {exc}") from exc

    if not eof:
        raise DXFError("missing EOF record")
    if not entities_found:
        raise DXFError("missing ENTITIES section")
    return inspector.report()


def inspect_file(path: str | Path, *, encoding: str = "utf-8-sig") -> dict[str, object]:
    """Inspect text DXF without modifying it, returning a JSON-ready report."""
    file = Path(path)
    try:
        with file.open("rb") as raw:
            if raw.read(22).startswith(b"AutoCAD Binary DXF"):
                raise DXFError("binary DXF is not supported; export as an ASCII DXF")
        with file.open("r", encoding=encoding, errors="strict", newline=None) as source:
            return _inspect_stream(source)
    except UnicodeError as exc:
        raise DXFError(
            f"cannot decode text using {encoding}; try --encoding with the export's code page"
        ) from exc
    except LookupError as exc:
        raise DXFError(f"unknown text encoding: {encoding}") from exc
    except OSError as exc:
        raise DXFError(str(exc)) from exc
