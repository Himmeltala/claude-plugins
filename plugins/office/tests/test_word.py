# @Author: Himmeltala
# @Date: 2026-12-02 13:27:21
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:52:41
# @FilePath: \plugins\office\tests\test_word.py
# @Description: Word 工具测试。

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import PNG_1PX  # noqa: E402

from docx import Document  # noqa: E402
from docx.oxml.ns import qn  # noqa: E402
from docx.shared import Cm, RGBColor  # noqa: E402

import common  # noqa: E402
import word  # noqa: E402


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
            self.assertEqual(
                out["outline"], [{"index": 0, "level": 1, "text": "第一章"}]
            )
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
            self.assertEqual(
                (insp["outline"][0]["level"], insp["outline"][0]["text"]),
                (1, "第一章"),
            )
            self.assertIsInstance(insp["outline"][0]["index"], int)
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


class TestWordInsertImage(unittest.TestCase):
    def test_append_image_with_caption(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "doc.docx"
            image = Path(d) / "dot.png"
            image.write_bytes(PNG_1PX)
            Document().save(path)

            res = word.word_insert_image({
                "path": str(path), "image": str(image),
                "caption": "图 1 测试", "width_cm": 2,
            })
            self.assertEqual(res["caption"], "图 1 测试")
            doc = Document(path)
            self.assertEqual(len(doc.inline_shapes), 1)
            self.assertEqual(doc.paragraphs[-1].text, "图 1 测试")

    def test_insert_after_paragraph(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "doc.docx"
            image = Path(d) / "dot.png"
            image.write_bytes(PNG_1PX)
            doc = Document()
            doc.add_paragraph("第一段")
            doc.add_paragraph("结尾")
            doc.save(path)

            word.word_insert_image({
                "path": str(path), "image": str(image),
                "position": "after", "selector": "第一段",
            })
            texts = [p.text for p in Document(path).paragraphs]
            self.assertEqual(texts[0], "第一段")
            self.assertEqual(len(Document(path).inline_shapes), 1)

    def test_missing_image_raises(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "doc.docx"
            Document().save(path)
            with self.assertRaises(common.ToolError):
                word.word_insert_image({
                    "path": str(path), "image": str(Path(d) / "missing.png"),
                })
