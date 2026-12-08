# @Author: Himmeltala
# @Date: 2026-12-02 13:27:21
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-08 13:39:33
# @FilePath: \plugins\office\tests\test_cli.py
# @Description: CLI、注册表、日志与端到端测试。

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import LOG_PATH, cli_json, run_cli  # noqa: E402

import excel  # noqa: E402
import excel.edit as excel_edit_module  # noqa: E402
import runner  # noqa: E402
import word  # noqa: E402
import word.constants as word_constants  # noqa: E402

EXPECTED_TOOLS = {
    "word_inspect", "word_create", "word_markdown", "word_fill_placeholders",
    "word_fill_table", "excel_inspect", "excel_read", "excel_create",
    "excel_write_rows", "excel_write_range",
    "excel_edit", "word_edit", "excel_export_csv", "excel_import_csv",
    "word_extract_markdown", "word_insert_image", "excel_format", "excel_profile",
    "pdf_extract_markdown",
}


class TestCLI(unittest.TestCase):
    def test_list_tools(self):
        tools = cli_json("list")
        self.assertEqual({t["name"] for t in tools}, EXPECTED_TOOLS)
        self.assertTrue(all(t.get("description") for t in tools))

    def test_schemas_include_input_schema(self):
        tools = cli_json("--schemas")
        self.assertEqual({t["name"] for t in tools}, EXPECTED_TOOLS)
        for item in tools:
            self.assertIn("inputSchema", item)

    def test_schema_for_one_tool(self):
        schema = cli_json("schema", "word_create")
        self.assertEqual(schema["type"], "object")
        self.assertIn("output", schema["properties"])

    def test_unknown_tool_exits_nonzero(self):
        proc = run_cli("no_such_tool", "--json", "{}")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("未知工具", proc.stderr)

    def test_bad_json_exits_nonzero(self):
        proc = run_cli("word_inspect", "--json", "{")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("参数解析失败", proc.stderr)

    def test_arguments_from_stdin(self):
        with tempfile.TemporaryDirectory() as d:
            out = str(Path(d) / "stdin.docx")
            proc = run_cli("word_create", stdin=json.dumps({
                "output": out,
                "blocks": [{"type": "paragraph", "text": "stdin"}],
            }))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(Path(out).exists())

    def test_create_via_json_flag(self):
        with tempfile.TemporaryDirectory() as d:
            out = str(Path(d) / "flag.docx")
            proc = run_cli("word_create", "--json", json.dumps({
                "output": out,
                "blocks": [{"type": "heading", "level": 1, "text": "CLI"}],
            }))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(Path(out).exists())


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


class TestRunnerBoundary(unittest.TestCase):
    def test_tool_call_writes_log_file(self):
        with tempfile.TemporaryDirectory() as d:
            out = str(Path(d) / "log.docx")
            runner.call_tool("word_create", {
                "output": out,
                "blocks": [{"type": "paragraph", "text": "日志"}],
            })
        text = LOG_PATH.read_text(encoding="utf-8")
        self.assertIn('"tool": "word_create"', text)
        self.assertIn('"isError": false', text)

    def test_unexpected_error_is_generic(self):
        def boom(args):
            raise ValueError("内部细节")

        with mock.patch.dict(runner.REGISTRY, {
            "word_inspect": {"schema": {"name": "word_inspect"}, "handler": boom}
        }):
            with self.assertRaises(RuntimeError) as ctx:
                runner.call_tool("word_inspect", {})
        self.assertIn("工具执行失败", str(ctx.exception))
        self.assertNotIn("内部细节", str(ctx.exception))


class TestEndToEnd(unittest.TestCase):
    def test_registry_has_all_tools(self):
        self.assertEqual(set(runner.build_registry()), EXPECTED_TOOLS)

    def test_cli_create_and_inspect(self):
        with tempfile.TemporaryDirectory() as d:
            out = str(Path(d) / "x.docx")
            created = run_cli("word_create", "--json", json.dumps({
                "output": out,
                "blocks": [{"type": "heading", "level": 1, "text": "验收"}],
            }))
            self.assertEqual(created.returncode, 0, created.stderr)
            check = cli_json("word_inspect", "--json", json.dumps({"path": out}))
            self.assertEqual(check["outline"][0]["text"], "验收")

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
