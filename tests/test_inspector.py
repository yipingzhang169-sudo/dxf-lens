from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from dxf_lens import DXFError, inspect_file

FIXTURE = Path(__file__).parent / "fixtures" / "inspection.dxf"


def drawing(*pairs: tuple[int, str | int]) -> str:
    groups = [(0, "SECTION"), (2, "ENTITIES"), *pairs, (0, "ENDSEC"), (0, "EOF")]
    return "".join(f"{code}\n{value}\n" for code, value in groups)


class InspectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "drawing.dxf"

    def test_report_counts_and_findings(self):
        original = FIXTURE.read_bytes()
        report = inspect_file(FIXTURE)
        self.assertEqual(report["schema_version"], 1)
        self.assertEqual(report["entity_count"], 9)  # BLOCKS contents not counted
        self.assertEqual(report["entity_types"], {"CIRCLE": 1, "INSERT": 1, "LINE": 6, "TEXT": 1})
        self.assertEqual(report["layers"]["CUT"]["total"], 6)
        self.assertEqual(report["layouts"], {"Layout1": 1, "Model": 8})
        self.assertEqual(report["unused_declared_layers"], ["UNUSED"])
        self.assertEqual(report["nonplanar_line_count"], 1)
        self.assertEqual(report["finding_count"], 4)
        findings = report["findings"]
        self.assertEqual([x["handle"] for x in findings["zero_length_lines"]], ["A3"])
        self.assertEqual(
            [[x["handle"] for x in group] for group in findings["duplicate_line_groups"]],
            [["A1", "A2"]],
        )
        self.assertEqual([x["handle"] for x in findings["invalid_lines"]], ["A5"])
        self.assertEqual([x["handle"] for x in findings["missing_layer_entities"]], ["A9"])
        self.assertEqual(FIXTURE.read_bytes(), original)

    def test_empty_drawing(self):
        self.path.write_text(drawing(), encoding="utf-8")
        self.assertEqual(inspect_file(self.path)["entity_count"], 0)

    def test_encoding_bom_and_crlf(self):
        self.path.write_bytes(drawing((0, "POINT"), (8, "零件")).replace("\n","\r\n")
                              .encode("utf-8-sig"))
        self.assertIn("零件", inspect_file(self.path)["layers"])

    def test_explicit_legacy_code_page(self):
        self.path.write_bytes(drawing((0, "POINT"), (8, "零件")).encode("cp936"))
        self.assertIn("零件", inspect_file(self.path, encoding="cp936")["layers"])
        with self.assertRaisesRegex(DXFError, "cannot decode"):
            inspect_file(self.path)

    def test_binary_rejected(self):
        self.path.write_bytes(b"AutoCAD Binary DXF\r\n\x1a\x00")
        with self.assertRaisesRegex(DXFError, "binary DXF"):
            inspect_file(self.path)

    def test_malformed_structure(self):
        cases = [
            ("0\nSECTION\n", "missing section name"),
            ("0\nEOF\n", "missing ENTITIES"),
            ("0\nSECTION\n2\nENTITIES\n0\nEOF\n", "EOF inside"),
            ("0\nSECTION\n2\nENTITIES\n0\nENDSEC\n", "missing EOF"),
            ("0\nSECTION\n2\nENTITIES\n8", "missing value"),
            ("bad\nSECTION\n", "invalid group code"),
            ("1080\nSECTION\n", "out of range"),
            (drawing() + "0\nLINE\n", "after EOF"),
            ("0\nENDSEC\n0\nEOF\n", "outside section"),
            ("0\nSECTION\n2\nENTITIES\n0\nSECTION\n2\nTABLES\n", "nested SECTION"),
        ]
        for content, message in cases:
            with self.subTest(message=message):
                self.path.write_text(content, encoding="utf-8")
                with self.assertRaisesRegex(DXFError, message):
                    inspect_file(self.path)

    def test_nonfinite_and_repeated_coordinates(self):
        self.path.write_text(drawing(
            (0, "LINE"), (8, "0"), (10, "NaN"), (20, 0), (11, 1), (21, 1),
            (0, "LINE"), (8, "0"), (10, 0), (10, 1), (20, 0), (11, 1), (21, 1),
        ), encoding="utf-8")
        issues = inspect_file(self.path)["findings"]["invalid_lines"]
        self.assertEqual(len(issues), 2)
        self.assertIn("non-finite", issues[0]["reason"])
        self.assertIn("repeated", issues[1]["reason"])

    def test_distinct_z_and_partial_overlap_not_duplicates(self):
        self.path.write_text(drawing(
            (0, "LINE"), (8, "0"), (10, 0), (20, 0), (11, 2), (21, 0),
            (0, "LINE"), (8, "0"), (10, 0), (20, 0), (30, 1), (11, 2), (21, 0), (31, 1),
            (0, "LINE"), (8, "0"), (10, 1), (20, 0), (11, 3), (21, 0),
        ), encoding="utf-8")
        self.assertEqual(inspect_file(self.path)["findings"]["duplicate_line_groups"], [])

    def test_group_comments_and_trailing_whitespace(self):
        self.path.write_text("999\nA comment\n" + drawing() + "\n \n", encoding="utf-8")
        self.assertEqual(inspect_file(self.path)["finding_count"], 0)

    def test_unknown_encoding_and_missing_path(self):
        self.path.write_text(drawing(), encoding="utf-8")
        with self.assertRaisesRegex(DXFError, "unknown text encoding"):
            inspect_file(self.path, encoding="not-an-encoding")
        with self.assertRaises(DXFError):
            inspect_file(self.path.with_name("missing.dxf"))


class CLITests(unittest.TestCase):
    def call(self, *args: str):
        return subprocess.run([sys.executable, "-m", "dxf_lens", *args],
                              capture_output=True, text=True, check=False)

    def test_json_output_and_exit_codes(self):
        result = self.call(str(FIXTURE), "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["entity_count"], 9)
        result = self.call(str(FIXTURE), "--json", "--fail-on-findings")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["finding_count"], 4)

    def test_text_output(self):
        result = self.call(str(FIXTURE))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Duplicate planar LINE group:", result.stdout)
        self.assertIn("@A1 [Model / CUT]", result.stdout)

    def test_error_no_traceback_or_partial_json(self):
        result = self.call(str(FIXTURE.with_name("does-not-exist.dxf")), "--json")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("dxf-lens:", result.stderr)
        self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
