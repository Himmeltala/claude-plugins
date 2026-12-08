# @Author: Himmeltala
# @Date: 2026-12-08 13:39:33
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-08 13:39:33
# @FilePath: \plugins\office\tests\test_pdf.py
# @Description: PDF 转 Markdown 工具测试。

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402,F401

import common  # noqa: E402
import pdf  # noqa: E402


def _make_pdf(path: Path, lines: list) -> None:
    """生成只含一段文本的单页 PDF，用于测试。"""
    content = "BT /F1 12 Tf 14 TL 72 720 Td\n"
    content += "".join(f"({line}) Tj T*\n" for line in lines)
    content += "ET"
    stream = content.encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    body = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref_offset = len(body)
    body += f"xref\n0 {len(objects) + 1}\n".encode()
    body += b"0000000000 65535 f \n"
    for offset in offsets:
        body += f"{offset:010d} 00000 n \n".encode()
    body += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n"
    ).encode()
    path.write_bytes(bytes(body))


class TestPdfExtractMarkdown(unittest.TestCase):
    def test_writes_markdown_with_page_marker(self):
        with tempfile.TemporaryDirectory() as d:
            source = Path(d) / "sample.pdf"
            target = Path(d) / "sample.md"
            _make_pdf(source, ["Hello PDF", "Second line"])

            result = pdf.pdf_extract_markdown({"path": str(source), "output": str(target)})

            self.assertEqual(result["pages"], 1)
            self.assertEqual(result["tables"], 0)
            text = target.read_text(encoding="utf-8")
            self.assertIn("<!-- page 1 -->", text)
            self.assertIn("Hello PDF", text)
            self.assertIn("Second line", text)

    def test_rejects_pdf_without_text_layer(self):
        with tempfile.TemporaryDirectory() as d:
            source = Path(d) / "blank.pdf"
            target = Path(d) / "blank.md"
            _make_pdf(source, [])

            with self.assertRaises(common.ToolError):
                pdf.pdf_extract_markdown({"path": str(source), "output": str(target)})
            self.assertFalse(target.exists())
