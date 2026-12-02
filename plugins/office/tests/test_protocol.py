import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import LOG_PATH, SERVER, rpc  # noqa: E402

import excel  # noqa: E402
import excel.edit as excel_edit_module  # noqa: E402
import server  # noqa: E402
import word  # noqa: E402
import word.constants as word_constants  # noqa: E402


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


EXPECTED_TOOLS = {
    "word_inspect", "word_create", "word_markdown", "word_fill_placeholders",
    "word_fill_table", "excel_inspect", "excel_read", "excel_create",
    "excel_write_rows", "excel_write_range",
    "excel_edit", "word_edit", "excel_export_csv", "excel_import_csv",
    "word_extract_markdown", "word_insert_image", "excel_format", "excel_profile",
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
