# DXF Lens

A read-only command-line preflight tool for ASCII/text DXF drawings. Check exported drawings for suspicious line geometry and understand their contents before opening them in CAD software or sharing them with teammates.

**No runtime dependencies • Python 3.10+ • No drawing uploads or changes**

[中文说明](#中文说明)

## Install

From a clone or downloaded source archive, in its directory:

```sh
python -m pip install .
dxf-lens --help
```

Alternatively, use `python -m dxf_lens` instead of `dxf-lens` after installation.
The project is not a published PyPI package.

## Quick start

```sh
dxf-lens drawing.dxf
dxf-lens drawing.dxf --json
dxf-lens drawing.dxf --encoding cp936
dxf-lens drawing.dxf --fail-on-findings
```

The last command exits with status 1 for detected findings, useful in export scripts or CI.
An ordinary inspection exits 0 even when there are findings. File, decoding and structural errors
exit 2 with a readable message on stderr; JSON output is emitted only for successful inspections.

Try the included deliberately imperfect drawing:

```sh
dxf-lens tests/fixtures/inspection.dxf
```

Abbreviated output:

```text
Entities: 9
Entity types:
  CIRCLE: 1
  INSERT: 1
  LINE: 6
  TEXT: 1
Layers (top-level ENTITIES):
  (missing): 1
  CHECK: 1
  CUT: 6
  NOTES: 1
Declared layers without top-level entities: UNUSED
Layouts:
  Layout1: 1
  Model: 8
Findings: 4
  Duplicate planar LINE group:
    line ... @A1 [Model / CUT]
    line ... @A2 [Model / CHECK]
```

The actual output also identifies a zero-length line, a line missing a coordinate, an entity
missing its layer, and a non-planar line excluded from duplicate checks. Line numbers refer to
the source file's group-code line, not a CAD viewport coordinate. Handles, when present, help
locate an entity in other tools.

## What it checks

- Counts top-level entity types, layer usage and model/paper layouts.
- Lists layer definitions found in the `TABLES` section, including those without top-level entities.
- Flags LINE entities with missing/repeated coordinates, non-finite values, or identical endpoints.
- Flags exact coincident nonzero XY-planar LINE segments (equal start/end Z), including reversed
  endpoints and segments on different layers. Different Z planes and different named layouts are
  kept separate.
- Reports missing, empty or repeated layer groups.
- Rejects binary DXF and common text-structure/encoding errors instead of silently returning an
  empty report. Defaults to UTF-8 (including BOM); use `--encoding` for older exports.

`--json` produces a versioned object with `schema_version`, `entity_count`, `entity_types`,
`layers`, `layouts`, `declared_layers`, `unused_declared_layers`, `nonplanar_line_count`,
`findings`, and `finding_count`. Each duplicate group is one finding (not one per entity).
Entity references contain the source line number, handle, layer and layout; a missing handle is
`null`. The Python library entry point is `dxf_lens.inspect_file(path, encoding="utf-8-sig")`.

### Limits

This is a lightweight preflight helper, not a DXF conformance checker or a substitute for CAD software.
It inspects the top-level `ENTITIES` section as stored. It does not expand block references,
interpret polyline vertices as line segments, triangulate meshes, process XREFs, or analyze arcs,
circles and other non-LINE geometry. Counts are records, not unique visible objects. Layer names are
reported as stored (surrounding whitespace removed); a declared layer called “unused” can still be
used inside a block. Unknown entity types are counted without interpretation.

The duplicate check uses exact numeric values of WCS LINE endpoints, not a tolerance, full geometric
overlap, style, thickness or visual equivalence. Intentional duplicates may be valid. Named layouts
are separated; unnamed paper-space entities share one reporting bucket. Invalid lines and zero-length
lines are not included in duplicate groups. The tool reads text pairs in a stream, but retains line
references for the duplicate check. It does not promise complete validation or certify a drawing for
manufacturing; manually review findings.

## Development

```sh
python -m pip install .
python -m unittest discover -s tests -v
```

Tests cover synthetic fixtures, encodings, malformed records, duplicate detection, and the CLI
exit contract. No proprietary drawings are included.

## 中文说明

**DXF Lens** 是一个专门用于文本 DXF 图纸初步检查的命令行工具，适用于机械制图、CAD 作业或图纸
交付前的快速核查。无需联网，不修改源图纸，不依赖第三方 Python 运行库。

在下载或克隆的项目目录中运行：

```sh
python -m pip install .
dxf-lens drawing.dxf
```

- 查看各图层、图元类型和布局中的图元记录数量。
- 检测零长度直线、丢失坐标以及正向或反向完全重合的平面直线。
- 使用 `--json` 获取机器可读报告，或使用 `--fail-on-findings` 在存在问题时返回退出码 1。
- 对较老的中文编码图纸，可尝试 `--encoding cp936`（应根据导出编码选择）。
- 文件无法读取、编码错误或常见结构损坏时返回退出码 2。

只检查文本 DXF 的顶层 ENTITIES，不支持二进制 DXF，不展开图块，不检查圆弧、尺寸、公差或全部
几何关系；重合检测仅针对精确相同端点的非零长度水平平面 LINE，不处理近似或局部重合。报告中的
未使用图层仅指顶层没有引用，不能据此判断图块中也未使用。检查结果仍需在 CAD 软件中确认。

## License

MIT (see [LICENSE](LICENSE)).
