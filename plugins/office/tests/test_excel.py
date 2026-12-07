# @Author: Himmeltala
# @Date: 2026-12-02 13:27:21
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:30:57
# @FilePath: \plugins\office\tests\test_excel.py
# @Description: Excel 工具测试。

import json
import sys
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402,F401

from openpyxl import Workbook, load_workbook  # noqa: E402
from openpyxl.styles import Font, PatternFill  # noqa: E402

import common  # noqa: E402
import excel  # noqa: E402
import excel.write as excel_write_module  # noqa: E402
from excel.shared import check_lossy, detect_lossy_parts  # noqa: E402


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
            parts = detect_lossy_parts(path)
            self.assertEqual(parts["shapes"], 1)
            with self.assertRaises(common.ToolError):
                check_lossy(path, force_loss=False)
            warnings = check_lossy(path, force_loss=True)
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

    def test_max_rows_raises_when_exceeded(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "book.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.append(["编号"])
            ws.append([1])
            ws.append([2])
            wb.save(path)
            with self.assertRaises(common.ToolError):
                excel.excel_profile({
                    "path": str(path), "sheet": 0, "max_rows": 1,
                })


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
