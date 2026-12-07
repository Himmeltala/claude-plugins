# @Author: Himmeltala
# @Date: 2026-12-04 10:09:41
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:30:57
# @FilePath: \plugins\office\tests\make_samples.py
# @Description: 生成测试用 docx 与 xlsx 样本。

# 生成 office 插件测试样本：一个带样式/表格/多 sheet 的 docx 与 xlsx。
from pathlib import Path

from docx import Document
from docx.shared import Cm, Pt
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

OUT = Path(__file__).parent / "samples"
OUT.mkdir(exist_ok=True)


def make_docx() -> Path:
    doc = Document()
    section = doc.sections[0]
    section.top_margin = Cm(2.0)
    section.footer.paragraphs[0].text = "页脚：测试页脚文本"

    h = doc.add_heading("项目测试报告", level=1)
    for run in h.runs:
        run.font.size = Pt(18)
    doc.add_paragraph(
        "这是一段正文，包含关键词 甲关键词 用于替换测试。"
    )
    p2 = doc.add_paragraph("第二段正文：占位符 {{user_name}} 与 {{date}}。")
    doc.add_paragraph(p2.text)  # 重复一次，验证全量替换计数
    doc.add_paragraph("列表段落。", style="List Bullet")
    doc.add_paragraph("有序列表段落。", style="List Number")

    table = doc.add_table(rows=3, cols=3)
    table.style = "Table Grid"
    for col, text in enumerate(["编号", "名称", "数量"]):
        table.rows[0].cells[col].text = text
    for row, values in enumerate([["1", "甲物料", 10], ["2", "乙物料", 20]], start=1):
        for col, value in enumerate(values):
            table.rows[row].cells[col].text = str(value)

    doc.add_heading("第二章 附录", level=1)
    doc.add_paragraph("附录正文。")
    path = OUT / "sample_report.docx"
    doc.save(str(path))
    return path


def make_xlsx() -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "数据"
    headers = ["编号", "名称", "金额"]
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="D9D9D9")
        cell.alignment = Alignment(horizontal="center")
    for row in [
        ["0001", "甲物料", 100.5],
        ["0002", "乙物料", 200.0],
        ["0003", "丙物料", None],
        ["", "空编号行", 300.0],
        ["0001", "甲物料", 100.5],
    ]:
        ws.append(row)
    ws.column_dimensions["A"].width = 10
    ws.freeze_panes = "A2"

    ws2 = wb.create_sheet("空表")
    ws2["A1"] = "占位"
    ws2.merge_cells("A1:B1")

    path = OUT / "sample_data.xlsx"
    wb.save(str(path))
    return path


if __name__ == "__main__":
    print(make_docx())
    print(make_xlsx())
