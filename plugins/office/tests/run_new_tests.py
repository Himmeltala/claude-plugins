# @Author: Himmeltala
# @Date: 2026-12-04 10:09:41
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:52:41
# @FilePath: \plugins\office\tests\run_new_tests.py
# @Description: 用命令行工具跑一遍新增场景并保存输出。

# 针对 v0.6.0 新增/修复行为的定向测试。
import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
OUT = HERE / "out_new"
SCRIPT = HERE / "cli_call.py"
PY = sys.executable
SAMPLES = HERE / "samples"


def fresh(name: str, suffix: str) -> Path:
    OUT.mkdir(exist_ok=True)
    dst = OUT / f"{name}{suffix}"
    shutil.copy2(SAMPLES / (name + suffix), dst)
    return dst


def call(index: int, label: str, tool: str, args: dict) -> dict:
    record = {"index": index, "label": label, "tool": tool, "args": args}
    proc = subprocess.run(
        [PY, str(SCRIPT), tool, json.dumps(args, ensure_ascii=False)],
        capture_output=True, text=True,
    )
    record["exit"] = proc.returncode
    record["stderr"] = proc.stderr
    try:
        record["result"] = json.loads(proc.stdout)
    except json.JSONDecodeError:
        record["result_raw"] = proc.stdout
    return record


def check(name: str, condition: bool, detail: str = "") -> None:
    print(("  PASS " if condition else "  FAIL ") + name + (f"  [{detail}]" if detail and not condition else ""))
    if not condition:
        sys.exit(1)


def main():
    docx = fresh("sample_report", ".docx")
    xlsx = fresh("sample_data", ".xlsx")
    n = 0

    def step(label, tool, args):
        nonlocal n
        n += 1
        record = call(n, label, tool, args)
        print(f"[{n:02d}] {label}: " + ("OK" if record["exit"] == 0 else "ERR "
              + str(record.get("result") or record.get("result_raw"))[:200]))
        return record

    # 1. write_rows 原地覆盖 warning
    r = step("原地写行应带 warning", "excel_write_rows", {
        "path": str(xlsx), "sheet": "数据",
        "rows": [{"编号": "0004", "名称": "丁物料"}],
        "output": str(OUT / "w1.xlsx"),
    })
    check("覆盖 warning 存在",
          any("覆盖" in w for w in r["result"]["warnings"]))

    # 2. word_edit contains 匹配
    r = step("contains 插入段落", "word_edit", {
        "path": str(docx), "operation": "insert_paragraph",
        "selector": "甲关键词", "text": "新段落", "match": "contains",
        "output": str(OUT / "w2.docx"),
    })
    check("changed=1", r["result"]["changed"] == 1)
    r = step("contains 多命中应报错", "word_edit", {
        "path": str(docx), "operation": "delete_paragraph",
        "selector": "占位符", "match": "contains",
        "output": str(OUT / "w3.docx"),
    })
    check("多命中报错", r["exit"] == 1 and "2 个" in r["stderr"])

    # 3. 占位符跨 run 换行保护
    from docx import Document
    doc = Document()
    p = doc.add_paragraph()
    p.add_run("值 {{k1}}")
    p.add_run("\n值 {{k2}}")
    doc.save(str(OUT / "w4.docx"))
    r = step("跨 run 换行占位符", "word_fill_placeholders", {
        "path": str(OUT / "w4.docx"), "values": {"k1": "甲", "k2": "乙"},
        "output": str(OUT / "w5.docx"),
    })
    text = Document(str(OUT / "w5.docx")).paragraphs[0].text
    check("换行保留", text == "值 甲\n值 乙", f"实际: {text!r}")

    # 4. excel_read include_formulas
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "公式表"
    ws["A1"], ws["B1"] = "项目", "合计"
    ws["A2"], ws["B2"] = "甲", 1
    ws["A3"], ws["B3"] = "乙", 2
    ws["B4"] = "=SUM(B2:B3)"
    wb.save(str(OUT / "w6.xlsx"))
    r = step("读公式+缓存值", "excel_read", {
        "path": str(OUT / "w6.xlsx"), "sheet": "公式表",
        "header_row": 1, "include_formulas": True,
    })
    b4 = r["result"]["rows"][2]["合计"]
    check("公式单元格返回 {formula,value}",
          isinstance(b4, dict) and b4["formula"] == "=SUM(B2:B3)", f"实际: {b4!r}")

    # 5. write_range 公式 warning
    r = step("写公式应带 warning", "excel_write_range", {
        "path": str(OUT / "w6.xlsx"), "sheet": "公式表",
        "anchor": "D1", "rows": [["=A2*2"]],
        "output": str(OUT / "w7.xlsx"),
    })
    check("公式 warning 存在",
          any("公式" in w for w in r["result"]["warnings"]))

    # 6. excel_inspect 样例行样式
    r = step("inspect 读样式", "excel_inspect", {"path": str(xlsx)})
    styles = r["result"]["sheet"]["sample_row_styles"]
    check("表头行有 bold 样式", styles[0][0].get("font") == "bold")
    check("表头行有 fill 样式", "fill" in styles[0][0])

    # 7. word_inspect outline 带 index
    r = step("inspect 大纲带序号", "word_inspect", {"path": str(docx)})
    check("outline 项含 index",
          all("index" in item for item in r["result"]["outline"])
          and r["result"]["outline"][0]["index"] == 0)

    # 8. extract 有序列表递增
    doc = Document()
    doc.add_heading("甲", level=1)
    doc.add_paragraph("第一项", style="List Number")
    doc.add_paragraph("第二项", style="List Number")
    doc.add_paragraph("分隔段")
    doc.add_paragraph("第三项", style="List Number")
    doc.save(str(OUT / "w8.docx"))
    r = step("有序列表递增编号", "word_extract_markdown", {
        "path": str(OUT / "w8.docx"), "output": str(OUT / "w9.md"),
    })
    md = (OUT / "w9.md").read_text(encoding="utf-8")
    check("1./2. 后遇普通段重置",
          "1. 第一项" in md and "2. 第二项" in md and "1. 第三项" in md,
          f"实际: {md!r}")

    # 9. export max_rows
    r = step("导出超上限应报错", "excel_export_csv", {
        "path": str(xlsx), "sheet": "数据",
        "output": str(OUT / "w10.csv"), "max_rows": 3,
    })
    check("max_rows 报错", r["exit"] == 1 and "max_rows" in r["stderr"])
    r = step("导出在上限内", "excel_export_csv", {
        "path": str(xlsx), "sheet": "数据",
        "output": str(OUT / "w11.csv"), "max_rows": 6,
    })
    check("rows_written=6", r["result"]["rows_written"] == 6)

    # 10. import BOM 提示：文件头带 UTF-8 BOM，内容用 ASCII（任意编码都能解码）。
    # 验证的是 BOM 检测 + 剥离路径，不是中文编码本身。
    (OUT / "w12.csv").write_bytes(b"\xef\xbb\xbfid,name\n1,a\n")
    r = step("导入带 BOM 的 CSV", "excel_import_csv", {
        "input": str(OUT / "w12.csv"), "output": str(OUT / "w13.xlsx"),
        "sheet": "BOM 表", "encoding": "utf-8",
    })
    check("BOM 提示存在",
          any("BOM" in w for w in r["result"]["warnings"]))
    from openpyxl import load_workbook
    a1 = load_workbook(str(OUT / "w13.xlsx"))["BOM 表"]["A1"].value
    check("BOM 已剥离且解码正确", a1 == "id", f"实际: {a1!r}")

    print("\n全部通过")


if __name__ == "__main__":
    main()
