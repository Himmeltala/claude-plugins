import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "mcp"))
LOG_PATH = Path(tempfile.mkdtemp(prefix="office-test-")) / "office.log"
os.environ["OFFICE_LOG"] = str(LOG_PATH)

import common  # noqa: E402
import excel  # noqa: E402
import excel.edit as excel_edit_module  # noqa: E402
import excel.write as excel_write_module  # noqa: E402
import server  # noqa: E402
import word  # noqa: E402
import word.constants as word_constants  # noqa: E402

from docx import Document  # noqa: E402
from docx.oxml.ns import qn  # noqa: E402
from docx.shared import Cm, RGBColor  # noqa: E402
from openpyxl import Workbook, load_workbook  # noqa: E402
from openpyxl.styles import Font, PatternFill  # noqa: E402

SERVER = ROOT / "mcp" / "server.py"

PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9Zl1sAAAAASUVORK5CYII="
)


def rpc(proc, payload):
    proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
    proc.stdin.flush()
    return json.loads(proc.stdout.readline())


class TestProtocol(unittest.TestCase):
    def setUp(self):
        self.proc = subprocess.Popen(
            [sys.executable, str(SERVER)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )

    def tearDown(self):
        self.proc.terminate()
        self.proc.wait(timeout=5)
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            if stream is not None:
                stream.close()

    def test_initialize_and_tools_list(self):
        init = rpc(self.proc, {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "0"},
            },
        })
        self.assertEqual(init["result"]["serverInfo"]["name"], "docs")
        self.proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        self.proc.stdin.flush()
        listing = rpc(self.proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertIsInstance(listing["result"]["tools"], list)

    def test_unknown_method(self):
        resp = rpc(self.proc, {"jsonrpc": "2.0", "id": 3, "method": "no/such"})
        self.assertEqual(resp["error"]["code"], -32601)


class TestWordInspect(unittest.TestCase):
    def test_reports_structure_without_text_by_default(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "sample.docx"
            doc = Document()
            doc.add_heading("第一章", level=1)
            doc.add_paragraph("正文")
            table = doc.add_table(rows=2, cols=2)
            table.cell(0, 0).text = "表头"
            table.cell(1, 0).text = "值"
            doc.sections[0].header.paragraphs[0].text = "页眉"
            doc.save(path)

            out = word.word_inspect({"path": str(path)})

            self.assertEqual(out["paragraph_count"], 2)
            self.assertEqual(out["outline"], [{"level": 1, "text": "第一章"}])
            self.assertEqual(out["tables"][0]["rows"], 2)
            self.assertEqual(out["tables"][0]["columns"], 2)
            self.assertEqual(out["sections"][0]["header_text"], "页眉")
            self.assertNotIn("text", out)


class TestWordCreate(unittest.TestCase):
    def test_builds_full_document(self):
        with tempfile.TemporaryDirectory() as d:
            image = Path(d) / "p.png"
            image.write_bytes(PNG_1PX)
            out = Path(d) / "manual.docx"
            word.word_create({
                "output": str(out),
                "header": "页眉",
                "footer": "页脚",
                "page_number": True,
                "properties": {"title": "手册"},
                "blocks": [
                    {"type": "cover", "title": "手册", "date": "2026-11-30"},
                    {"type": "heading", "level": 1, "text": "第一章"},
                    {"type": "paragraph", "text": "正文", "first_line_indent": True},
                    {"type": "list", "items": ["甲", "乙"], "ordered": False},
                    {"type": "table", "headers": ["编号", "名称"], "rows": [["1", "站点"]]},
                    {"type": "code", "text": "print(1)\nprint(2)"},
                    {"type": "image", "path": str(image), "width_cm": 2, "caption": "图 1"},
                    {"type": "page_break"},
                    {"type": "toc", "depth": 2},
                ],
            })

            self.assertTrue(out.exists())
            insp = word.word_inspect({"path": str(out), "include_text": True})
            self.assertEqual(insp["outline"][0], {"level": 1, "text": "第一章"})
            self.assertEqual(insp["tables"][0]["rows"], 2)
            self.assertEqual(insp["images"], 1)
            doc = Document(out)
            self.assertEqual(doc.sections[0].header.paragraphs[0].text, "页眉")
            self.assertIn('TOC \\o "1-2"', doc.element.xml)
            normal = doc.styles["Normal"].element
            self.assertEqual(normal.rPr.rFonts.get(qn("w:eastAsia")), "宋体")
            heading = doc.styles["Heading 1"].element
            self.assertEqual(heading.rPr.rFonts.get(qn("w:eastAsia")), "黑体")


class TestWordMarkdown(unittest.TestCase):
    def test_converts_common_markdown(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "note.docx"
            md = (
                "# 标题\n\n"
                "正文 **粗体** 和 `code`。\n\n"
                "- 甲\n- 乙\n\n"
                "| A | B |\n| --- | --- |\n| 1 | 2 |\n\n"
                "```python\nprint(1)\n```\n"
            )
            word.word_markdown({"output": str(out), "markdown": md})

            doc = Document(out)
            self.assertEqual(doc.paragraphs[0].style.name, "Heading 1")
            bold = [r for p in doc.paragraphs for r in p.runs if r.bold]
            self.assertEqual(bold[0].text, "粗体")
            self.assertEqual(doc.tables[0].cell(1, 1).text, "2")
            self.assertTrue(any(p.style.name == "List Bullet" for p in doc.paragraphs))


class TestWordFillPlaceholders(unittest.TestCase):
    def test_replaces_split_runs_and_backs_up(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "tpl.docx"
            doc = Document()
            p = doc.add_paragraph()
            p.add_run("你好 {{")
            p.add_run("name")
            p.add_run("}}，再见")
            doc.add_table(rows=1, cols=1).cell(0, 0).text = "{{city}}"
            doc.sections[0].header.paragraphs[0].text = "{{title}}"
            doc.save(path)

            res = word.word_fill_placeholders({
                "path": str(path),
                "values": {"name": "世界", "city": "昆明", "title": "报告"},
            })

            self.assertEqual(res["replaced"], 3)
            filled = Document(path)
            self.assertEqual(filled.paragraphs[0].text, "你好 世界，再见")
            self.assertEqual(filled.tables[0].cell(0, 0).text, "昆明")
            self.assertEqual(filled.sections[0].header.paragraphs[0].text, "报告")
            backup = Document(str(path) + ".bak")
            self.assertEqual(backup.paragraphs[0].text, "你好 {{name}}，再见")

    def test_strict_raises_on_missing_value(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "tpl.docx"
            doc = Document()
            doc.add_paragraph("{{missing}}")
            doc.save(path)
            with self.assertRaises(common.ToolError):
                word.word_fill_placeholders({
                    "path": str(path), "values": {}, "strict": True,
                })


class TestWordFillTable(unittest.TestCase):
    def test_replace_keeps_prototype_style(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "tpl.docx"
            doc = Document()
            table = doc.add_table(rows=3, cols=2)
            table.cell(0, 0).text = "编号"
            table.cell(0, 1).text = "名称"
            table.cell(1, 0).text = "旧1"
            table.cell(1, 1).text = "旧名"
            row = table.rows[1]
            row.height = Cm(0.8)
            run = row.cells[0].paragraphs[0].runs[0]
            run.font.bold = True
            run.font.color.rgb = RGBColor(0xFF, 0x00, 0x00)
            doc.save(path)

            res = word.word_fill_table({
                "path": str(path),
                "table": ["编号", "名称"],
                "rows": [["1", "站点A"], ["2", "站点B"]],
            })

            self.assertEqual(res["table_index"], 0)
            self.assertEqual(res["rows_written"], 2)
            filled = Document(path)
            table2 = filled.tables[0]
            self.assertEqual(len(table2.rows), 3)
            self.assertEqual(table2.cell(1, 0).text, "1")
            self.assertEqual(table2.cell(2, 1).text, "站点B")
            self.assertTrue(table2.cell(1, 0).paragraphs[0].runs[0].font.bold)
            self.assertEqual(table2.cell(1, 0).paragraphs[0].runs[0].font.color.rgb,
                             RGBColor(0xFF, 0x00, 0x00))
            self.assertAlmostEqual(table2.rows[1].height.cm, 0.8, places=1)

    def test_append_mode_keeps_existing_rows(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "tpl.docx"
            doc = Document()
            table = doc.add_table(rows=2, cols=2)
            table.cell(0, 0).text = "编号"
            table.cell(0, 1).text = "名称"
            table.cell(1, 0).text = "旧"
            table.cell(1, 1).text = "旧名"
            doc.save(path)

            res = word.word_fill_table({
                "path": str(path), "table": ["编号", "名称"],
                "rows": [["1", "新"]], "mode": "append",
            })

            self.assertEqual(res["rows_written"], 1)
            filled = Document(path)
            self.assertEqual(len(filled.tables[0].rows), 3)
            self.assertEqual(filled.tables[0].cell(2, 0).text, "1")


class TestExcelInspectRead(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "book.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.title = "数据"
        ws.append(["编号", "名称"])
        ws.append([1, "甲"])
        ws.append([2, "乙"])
        ws.merge_cells("D1:E1")
        ws.column_dimensions["A"].width = 12
        wb.save(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_inspect_reports_structure_and_samples(self):
        out = excel.excel_inspect({"path": str(self.path), "sample_rows": 2})
        self.assertEqual(out["sheets"][0]["name"], "数据")
        self.assertEqual(out["sheets"][0]["max_row"], 3)
        self.assertIn("D1:E1", out["sheets"][0]["merged"])
        self.assertEqual(out["sheet"]["sample_rows"][0], ["编号", "名称"])

    def test_read_header_columns_limit(self):
        out = excel.excel_read({
            "path": str(self.path), "sheet": "数据", "header_row": 1,
            "columns": ["名称"], "limit": 1,
        })
        self.assertEqual(out["rows"], [{"名称": "甲"}])
        self.assertEqual(out["total_rows"], 2)
        self.assertTrue(out["truncated"])

    def test_duplicate_header_raises(self):
        wb = Workbook()
        ws = wb.active
        ws.append(["编号", "编号"])
        path = Path(self.tmp.name) / "dup.xlsx"
        wb.save(path)
        with self.assertRaises(common.ToolError):
            excel.excel_read({"path": str(path), "sheet": 0, "header_row": 1})

    def test_read_range_returns_matrix(self):
        out = excel.excel_read({
            "path": str(self.path), "sheet": "数据", "range": "B2:B3",
        })
        self.assertEqual(out["rows"], [["甲"], ["乙"]])
        self.assertFalse(out["truncated"])


class TestExcelCreate(unittest.TestCase):
    def test_creates_two_sheets_with_styles(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "new.xlsx"
            excel.excel_create({
                "output": str(out),
                "sheets": [
                    {
                        "name": "汇总",
                        "headers": ["编号", "编码", "备注"],
                        "rows": [["1", "00123456789012345678", "甲"]],
                        "widths": {"A": 10},
                        "freeze": "A2",
                        "autofilter": True,
                        "merges": ["A3:C3"],
                        "text_columns": ["编码"],
                    },
                    {"name": "明细", "headers": ["项目"], "rows": [["乙"]]},
                ],
            })
            wb = load_workbook(out)
            self.assertEqual(wb.sheetnames, ["汇总", "明细"])
            ws = wb["汇总"]
            self.assertEqual(ws["A1"].value, "编号")
            self.assertTrue(ws["A1"].font.bold)
            self.assertEqual(ws.freeze_panes, "A2")
            self.assertEqual(ws.auto_filter.ref, "A1:C2")
            self.assertIn("A3:C3", {str(r) for r in ws.merged_cells.ranges})
            self.assertEqual(ws["B2"].number_format, "@")
            self.assertEqual(ws["B2"].value, "00123456789012345678")
            self.assertEqual(ws.column_dimensions["A"].width, 10)


class TestExcelWriteRows(unittest.TestCase):
    def _template(self, directory):
        path = Path(directory) / "tpl.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.title = "模板"
        ws.merge_cells("A1:C1")
        ws["A1"] = "标题"
        ws.append([])
        ws.append(["编号", "名称", "编码"])
        ws.append(["x", "y", "z"])
        for col in range(1, 4):
            cell = ws.cell(4, col)
            cell.font = Font(bold=True)
            cell.fill = PatternFill("solid", fgColor="FFF2CC")
        ws.row_dimensions[4].height = 30
        wb.save(path)
        return path

    def test_fills_template_preserving_prototype_and_backup(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._template(d)
            res = excel.excel_write_rows({
                "path": str(path),
                "sheet": "模板",
                "header_match": ["编号", "名称", "编码"],
                "clear_existing": True,
                "as_text": True,
                "rows": [{"编号": "001", "名称": "甲", "编码": "12345678901234567890"}],
            })
            self.assertEqual(res["header_row"], 3)
            self.assertEqual(res["rows_written"], 1)
            wb = load_workbook(path)
            ws = wb["模板"]
            self.assertEqual(ws["A4"].value, "001")
            self.assertEqual(ws["C4"].value, "12345678901234567890")
            self.assertEqual(ws["C4"].number_format, "@")
            self.assertTrue(ws["A4"].font.bold)
            self.assertTrue(ws["A4"].fill.fgColor.rgb.endswith("FFF2CC"))
            self.assertEqual(ws.row_dimensions[4].height, 30)
            self.assertTrue(Path(str(path) + ".bak").exists())

    def test_preflight_refuses_shapes_unless_forced(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "shapes.xlsx"
            with zipfile.ZipFile(path, "w") as z:
                z.writestr(
                    "xl/drawings/drawing1.xml",
                    '<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing">'
                    "<xdr:sp/></xdr:wsDr>",
                )
            parts = excel.detect_lossy_parts(path)
            self.assertEqual(parts["shapes"], 1)
            with self.assertRaises(common.ToolError):
                excel.check_lossy(path, force_loss=False)
            warnings = excel.check_lossy(path, force_loss=True)
            self.assertTrue(warnings)

    def test_multi_row_header_starts_after_header(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "multi.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.title = "表"
            ws.append(["基础", "基础", "基础"])
            ws.append(["编号", "名称", "编码"])
            ws.append(["x", "y", "z"])
            wb.save(path)

            res = excel.excel_write_rows({
                "path": str(path), "sheet": "表",
                "header_match": ["编号", "名称", "编码"], "header_rows": 2,
                "clear_existing": True,
                "rows": [["1", "甲", "001"]],
            })

            self.assertEqual(res["header_row"], 2)
            ws2 = load_workbook(path)["表"]
            self.assertEqual(ws2["A3"].value, "1")

    def test_xlsm_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "bad.xlsm"
            path.write_bytes(b"not a workbook")
            with self.assertRaises(common.ToolError):
                excel.excel_write_rows({
                    "path": str(path), "sheet": 0, "rows": [["x"]],
                })


class TestExcelWriteRange(unittest.TestCase):
    def test_writes_matrix_at_anchor(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "book.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.title = "数据"
            wb.save(path)
            out = Path(d) / "out.xlsx"

            res = excel.excel_write_range({
                "path": str(path), "sheet": "数据", "anchor": "B2",
                "rows": [[1, 2], [3, 4]], "output": str(out),
            })

            self.assertEqual(res["rows_written"], 2)
            self.assertTrue(out.exists())
            filled = load_workbook(out)["数据"]
            self.assertEqual(filled["B2"].value, 1)
            self.assertEqual(filled["C3"].value, 4)
            self.assertFalse(Path(str(path) + ".bak").exists())


class TestExcelProfile(unittest.TestCase):
    def test_counts_only_without_values(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "book.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.title = "数据"
            ws.append(["编号", "名称", "数量"])
            ws.append(["1", "甲", 10])
            ws.append(["1", "甲", 10])
            ws.append(["2", None, "十"])
            wb.save(path)

            res = excel.excel_profile({
                "path": str(path), "sheet": "数据", "header_row": 1,
            })
            self.assertEqual(res["rows"], 3)
            self.assertEqual(res["duplicate_rows"], 1)
            stats = {c["name"]: c for c in res["column_stats"]}
            self.assertEqual(stats["名称"]["empty"], 1)
            self.assertEqual(stats["数量"]["types"], {"int": 2, "str": 1})
            self.assertEqual(stats["编号"]["distinct"], 2)
            self.assertNotIn("甲", json.dumps(res, ensure_ascii=False))

    def test_without_header_uses_column_letters(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "book.xlsx"
            wb = Workbook()
            wb.active.append([1, 2])
            wb.save(path)
            res = excel.excel_profile({
                "path": str(path), "sheet": 0, "has_header": False,
            })
            self.assertEqual([c["name"] for c in res["column_stats"]], ["A", "B"])


class TestExcelFormat(unittest.TestCase):
    def test_applies_styles_to_range(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "book.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.title = "数据"
            ws.append(["编号", "名称"])
            ws.append([1, "甲"])
            wb.save(path)

            res = excel.excel_format({
                "path": str(path), "sheet": "数据", "range": "A1:B1",
                "bold": True, "fill": "FFF2CC", "horizontal": "center",
                "border": "thin", "column_width": 14,
            })
            self.assertEqual(res["cells"], 2)
            ws2 = load_workbook(path)["数据"]
            self.assertTrue(ws2["A1"].font.bold)
            self.assertTrue(ws2["B1"].fill.fgColor.rgb.endswith("FFF2CC"))
            self.assertEqual(ws2["A1"].alignment.horizontal, "center")
            self.assertEqual(ws2["A1"].border.left.style, "thin")
            self.assertEqual(ws2.column_dimensions["A"].width, 14)

    def test_requires_style_attribute(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "book.xlsx"
            Workbook().save(path)
            with self.assertRaises(common.ToolError):
                excel.excel_format({
                    "path": str(path), "sheet": 0, "range": "A1",
                })


class TestWordExtractMarkdown(unittest.TestCase):
    def test_extracts_blocks_in_document_order(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "doc.docx"
            doc = Document()
            doc.add_heading("第一章", level=1)
            doc.add_paragraph("正文")
            doc.add_paragraph("甲", style="List Bullet")
            table = doc.add_table(rows=2, cols=2)
            table.cell(0, 0).text = "编号"
            table.cell(0, 1).text = "名称"
            table.cell(1, 0).text = "1"
            table.cell(1, 1).text = "站点"
            doc.add_paragraph("表后")
            doc.save(path)
            out = Path(d) / "doc.md"

            res = word.word_extract_markdown({
                "path": str(path), "output": str(out),
            })
            self.assertEqual(res["headings"], 1)
            self.assertEqual(res["tables"], 1)
            text = out.read_text(encoding="utf-8")
            self.assertIn("# 第一章", text)
            self.assertIn("- 甲", text)
            self.assertIn("| 编号 | 名称 |", text)
            self.assertLess(text.index("| 编号"), text.index("表后"))


class TestCsvInterop(unittest.TestCase):
    def test_export_preserves_text_and_dates(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "book.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.title = "数据"
            ws.append(["编号", "名称", "日期"])
            ws.append(["001", "甲", date(2026, 12, 1)])
            wb.save(path)
            out = Path(d) / "out.csv"

            res = excel.excel_export_csv({
                "path": str(path), "sheet": "数据", "output": str(out),
            })
            self.assertEqual(res["rows_written"], 2)
            text = out.read_text(encoding="utf-8-sig")
            self.assertIn("001,甲,2026-12-01", text)

    def test_import_gbk_without_type_inference(self):
        with tempfile.TemporaryDirectory() as d:
            source = Path(d) / "data.csv"
            source.write_bytes("编号,名称\n001,甲\n".encode("gb18030"))
            out = Path(d) / "out.xlsx"

            res = excel.excel_import_csv({
                "input": str(source), "output": str(out), "sheet": "导入",
            })
            self.assertEqual(res["encoding"], "gb18030")
            self.assertEqual(res["rows_written"], 2)
            ws = load_workbook(out)["导入"]
            self.assertEqual(ws["A2"].value, "001")

    def test_invalid_sheet_name_raises_tool_error(self):
        with tempfile.TemporaryDirectory() as d:
            source = Path(d) / "data.csv"
            source.write_text("编号\n1\n", encoding="utf-8")
            out = Path(d) / "out.xlsx"
            with self.assertRaises(common.ToolError):
                excel.excel_import_csv({
                    "input": str(source), "output": str(out), "sheet": "a/b",
                })

    def test_import_adds_sheet_and_backs_up(self):
        with tempfile.TemporaryDirectory() as d:
            source = Path(d) / "data.csv"
            source.write_text("编号,名称\n1,甲\n", encoding="utf-8-sig")
            out = Path(d) / "book.xlsx"
            wb = Workbook()
            wb.active.title = "原有"
            wb.save(out)

            excel.excel_import_csv({
                "input": str(source), "output": str(out), "sheet": "导入",
            })
            self.assertEqual(load_workbook(out).sheetnames, ["原有", "导入"])
            self.assertTrue(Path(str(out) + ".bak").exists())


class TestWordEdit(unittest.TestCase):
    def test_replace_split_runs_and_tables(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "doc.docx"
            doc = Document()
            p = doc.add_paragraph()
            p.add_run("你好 {{")
            p.add_run("name")
            p.add_run("}}，再见")
            doc.add_table(rows=1, cols=1).cell(0, 0).text = "旧值"
            doc.save(path)

            res = word.word_edit({
                "path": str(path), "operation": "replace",
                "find": "{{name}}", "replace": "世界",
            })
            self.assertEqual(res["changed"], 1)

            res = word.word_edit({
                "path": str(path), "operation": "replace",
                "find": "旧值", "replace": "新值", "scope": "tables",
            })
            self.assertEqual(res["changed"], 1)
            edited = Document(path)
            self.assertEqual(edited.paragraphs[0].text, "你好 世界，再见")
            self.assertEqual(edited.tables[0].cell(0, 0).text, "新值")
            self.assertTrue(Path(str(path) + ".bak").exists())

    def test_insert_and_delete_paragraph(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "doc.docx"
            doc = Document()
            doc.add_paragraph("第一段")
            doc.add_paragraph("结尾")
            doc.save(path)

            inserted = word.word_edit({
                "path": str(path), "operation": "insert_paragraph",
                "selector": 0, "position": "after", "text": "插入段",
            })
            self.assertEqual(inserted["changed"], 1)
            deleted = word.word_edit({
                "path": str(path), "operation": "delete_paragraph",
                "selector": "结尾",
            })
            self.assertEqual(deleted["changed"], 1)
            self.assertEqual([p.text for p in Document(path).paragraphs],
                             ["第一段", "插入段"])

    def test_delete_table_by_header(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "doc.docx"
            doc = Document()
            doc.add_paragraph("正文")
            table = doc.add_table(rows=1, cols=2)
            table.cell(0, 0).text = "编号"
            table.cell(0, 1).text = "名称"
            doc.save(path)

            res = word.word_edit({
                "path": str(path), "operation": "delete_table",
                "table": ["编号", "名称"],
            })
            self.assertEqual(res["changed"], 1)
            self.assertEqual(len(Document(path).tables), 0)

    def test_missing_selector_raises(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "doc.docx"
            Document().save(path)
            with self.assertRaises(common.ToolError):
                word.word_edit({
                    "path": str(path), "operation": "delete_paragraph",
                    "selector": "不存在",
                })

    def test_regex_matching_empty_raises(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "doc.docx"
            doc = Document()
            doc.add_paragraph("ab")
            doc.save(path)
            with self.assertRaises(common.ToolError):
                word.word_edit({
                    "path": str(path), "operation": "replace",
                    "find": "x*", "replace": "Z", "regex": True,
                })


class TestExcelEdit(unittest.TestCase):
    def _book(self, directory):
        path = Path(directory) / "book.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.title = "数据"
        ws.append(["编号", "名称"])
        ws.append([1, "甲"])
        wb.save(path)
        return path

    def test_sheet_operations(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._book(d)
            added = excel.excel_edit({
                "path": str(path), "operation": "add_sheet", "name": "汇总",
            })
            self.assertEqual(added["sheet"], "汇总")
            renamed = excel.excel_edit({
                "path": str(path), "operation": "rename_sheet",
                "sheet": "汇总", "new_name": "统计",
            })
            self.assertEqual(renamed["sheet"], "统计")
            copied = excel.excel_edit({
                "path": str(path), "operation": "copy_sheet",
                "sheet": "数据", "new_name": "副本",
            })
            self.assertEqual(copied["sheet"], "副本")
            deleted = excel.excel_edit({
                "path": str(path), "operation": "delete_sheet", "sheet": "副本",
            })
            self.assertEqual(deleted["affected"], 1)
            self.assertEqual(load_workbook(path).sheetnames, ["数据", "统计"])
            self.assertTrue(Path(str(path) + ".bak").exists())

    def test_insert_and_delete_rows_warns_merges_and_formulas(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._book(d)
            wb = load_workbook(path)
            ws = wb["数据"]
            ws.merge_cells("A1:B1")
            ws["D2"] = "=SUM(A2:A3)"
            wb.save(path)

            inserted = excel.excel_edit({
                "path": str(path), "operation": "insert_rows",
                "sheet": "数据", "at": 2, "count": 1,
            })
            self.assertEqual(inserted["affected"], 1)
            self.assertTrue(any("合并区域" in w for w in inserted["warnings"]))
            self.assertTrue(any("公式" in w for w in inserted["warnings"]))

            removed = excel.excel_edit({
                "path": str(path), "operation": "delete_columns",
                "sheet": "数据", "at": "D", "count": 1,
            })
            self.assertEqual(removed["affected"], 1)

    def test_rejects_deleting_last_sheet(self):
        with tempfile.TemporaryDirectory() as d:
            path = self._book(d)
            with self.assertRaises(common.ToolError):
                excel.excel_edit({
                    "path": str(path), "operation": "delete_sheet", "sheet": "数据",
                })


EXPECTED_TOOLS = {
    "word_inspect", "word_create", "word_markdown", "word_fill_placeholders",
    "word_fill_table", "excel_inspect", "excel_read", "excel_create",
    "excel_write_rows", "excel_write_range",
    "excel_edit", "word_edit", "excel_export_csv", "excel_import_csv",
    "word_extract_markdown", "excel_format", "excel_profile",
}


class TestSchemaConsistency(unittest.TestCase):
    def test_edit_enums_match_constants(self):
        word_schema = word.TOOLS["word_edit"]["schema"]["inputSchema"]["properties"]
        self.assertEqual(word_schema["operation"]["enum"], list(word_constants.EDIT_OPERATIONS))
        self.assertEqual(word_schema["scope"]["enum"], list(word_constants.EDIT_SCOPES))
        self.assertEqual(
            word_schema["position"]["enum"], list(word_constants.INSERT_POSITIONS)
        )
        fill_schema = word.TOOLS["word_fill_table"]["schema"]["inputSchema"]["properties"]
        self.assertEqual(fill_schema["mode"]["enum"], list(word_constants.FILL_MODES))
        excel_schema = excel.TOOLS["excel_edit"]["schema"]["inputSchema"]["properties"]
        self.assertEqual(
            excel_schema["operation"]["enum"],
            list(excel_edit_module.SHEET_OPERATIONS),
        )


class TestAtomicSave(unittest.TestCase):
    def test_writer_failure_keeps_original(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "a.txt"
            path.write_text("original", encoding="utf-8")

            def fail(temp):
                raise RuntimeError("boom")

            with self.assertRaises(RuntimeError):
                common.atomic_save(path, False, fail)
            self.assertEqual(path.read_text(encoding="utf-8"), "original")
            self.assertEqual(
                [item.name for item in Path(d).iterdir()], ["a.txt"]
            )


class TestWriteColumns(unittest.TestCase):
    class Sheet:
        max_column = 3

    def test_array_rows_use_sheet_width(self):
        columns = excel_write_module._write_columns(
            self.Sheet(), [["a", "b"]], {False}, None, {"A": 1}
        )
        self.assertEqual(columns, [("A", 1), ("B", 2), ("C", 3)])

    def test_dict_rows_require_known_headers(self):
        with self.assertRaises(common.ToolError):
            excel_write_module._write_columns(
                self.Sheet(), [{"缺失": "x"}], {True}, None, {"A": 1}
            )


class TestServerBoundary(unittest.TestCase):
    def test_tool_call_writes_log_file(self):
        with tempfile.TemporaryDirectory() as d:
            out = str(Path(d) / "log.docx")
            response = server.handle_request({
                "jsonrpc": "2.0", "id": 8, "method": "tools/call",
                "params": {"name": "word_create", "arguments": {
                    "output": out,
                    "blocks": [{"type": "paragraph", "text": "日志"}],
                }},
            })
        self.assertFalse(response["result"]["isError"])
        text = LOG_PATH.read_text(encoding="utf-8")
        self.assertIn('"tool": "word_create"', text)
        self.assertIn('"isError": false', text)

    def test_unexpected_error_is_generic(self):
        def boom(args):
            raise ValueError("内部细节")

        with mock.patch.dict(server.REGISTRY, {
            "word_inspect": {"schema": {"name": "word_inspect"}, "handler": boom}
        }):
            response = server.handle_request({
                "jsonrpc": "2.0", "id": 9, "method": "tools/call",
                "params": {"name": "word_inspect", "arguments": {}},
            })
        text = response["result"]["content"][0]["text"]
        self.assertIn("工具执行失败", text)
        self.assertNotIn("内部细节", text)


class TestEndToEnd(unittest.TestCase):
    def test_registry_has_all_tools(self):
        self.assertEqual(set(server.build_registry()), EXPECTED_TOOLS)

    def test_protocol_tools_list_and_call(self):
        with tempfile.TemporaryDirectory() as d:
            out = str(Path(d) / "x.docx")
            proc = subprocess.Popen(
                [sys.executable, str(SERVER)], stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8",
            )
            try:
                rpc(proc, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                           "params": {"protocolVersion": "2024-11-05",
                                      "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}})
                listing = rpc(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
                self.assertEqual({t["name"] for t in listing["result"]["tools"]}, EXPECTED_TOOLS)
                called = rpc(proc, {
                    "jsonrpc": "2.0", "id": 3, "method": "tools/call",
                    "params": {"name": "word_create", "arguments": {
                        "output": out,
                        "blocks": [{"type": "heading", "level": 1, "text": "验收"}],
                    }},
                })
                self.assertFalse(called["result"]["isError"])
                self.assertTrue(Path(out).exists())
            finally:
                proc.terminate()
                proc.wait(timeout=5)
                for stream in (proc.stdin, proc.stdout, proc.stderr):
                    if stream is not None:
                        stream.close()

    def test_manual_and_workbook_flow(self):
        with tempfile.TemporaryDirectory() as d:
            docx_path = Path(d) / "手册.docx"
            word.word_create({
                "output": str(docx_path),
                "blocks": [
                    {"type": "cover", "title": "验收手册"},
                    {"type": "heading", "level": 1, "text": "概述"},
                    {"type": "paragraph", "text": "正文"},
                    {"type": "table", "headers": ["项", "值"], "rows": [["版本", "1.0"]]},
                    {"type": "toc", "depth": 2},
                ],
            })
            check = word.word_inspect({"path": str(docx_path)})
            self.assertEqual(check["outline"][0]["text"], "概述")
            self.assertEqual(check["tables"][0]["rows"], 2)

            xlsx_path = Path(d) / "用例.xlsx"
            excel.excel_create({
                "output": str(xlsx_path),
                "sheets": [{"name": "用例", "headers": ["编号", "步骤"],
                            "rows": [["TC-01", "打开页面"]]}],
            })
            excel.excel_write_rows({
                "path": str(xlsx_path), "sheet": "用例", "header_match": ["编号", "步骤"],
                "rows": [["TC-02", "提交表单"], ["TC-03", "查看结果"]],
            })
            read = excel.excel_read({"path": str(xlsx_path), "sheet": "用例",
                                           "header_row": 1, "limit": 10})
            self.assertEqual([r["编号"] for r in read["rows"]], ["TC-02", "TC-03"])
