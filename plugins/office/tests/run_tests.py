# @Author: Himmeltala
# @Date: 2026-12-04 10:09:41
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:30:57
# @FilePath: \plugins\office\tests\run_tests.py
# @Description: 用命令行工具跑一遍主流程并保存输出。

# 用命令行工具对测试样本跑一遍，把每次工具返回原文存到 tests/out/ 供分析。
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent
SAMPLES = HERE / "samples"
OUT = HERE / "out"
SCRIPT = HERE / "cli_call.py"
PY = sys.executable


def fresh(name: str, suffix: str) -> Path:
    dst = OUT / f"{name}{suffix}"
    src = SAMPLES / (name + suffix)
    shutil.copy2(src, dst)
    return dst


def call(index: int, label: str, tool: str, args: dict) -> dict:
    record = {"index": index, "label": label, "tool": tool, "args": args}
    proc = subprocess.run(
        [PY, str(SCRIPT), tool, json.dumps(args, ensure_ascii=False)],
        capture_output=True,
        text=True,
    )
    record["exit"] = proc.returncode
    try:
        record["result"] = json.loads(proc.stdout)
    except json.JSONDecodeError:
        record["result_raw"] = proc.stdout
    record["stderr"] = proc.stderr.strip()
    return record


def make_diagram() -> None:
    from PIL import Image
    image = Image.new("RGB", (320, 200), "white")
    for x in range(0, 320, 40):
        for y in range(0, 200, 40):
            image.putpixel((x, y), (0, 0, 0))
    image.save(OUT / "diagram.png")


def main():
    OUT.mkdir(exist_ok=True)
    make_diagram()
    docx = fresh("sample_report", ".docx")
    xlsx = fresh("sample_data", ".xlsx")
    records = []
    n = 0

    def step(label, tool, args):
        nonlocal n
        n += 1
        records.append(call(n, label, tool, args))
        status = "OK " if records[-1]["exit"] == 0 else "ERR"
        print(f"[{n:02d}] {status} {label}")

    # ---------- Word ----------
    step("inspect 结构", "word_inspect", {"path": str(docx)})
    step("inspect 带文本", "word_inspect", {"path": str(docx), "include_text": True, "max_paragraphs": 5})
    step("占位符替换", "word_fill_placeholders", {
        "path": str(docx),
        "values": {"user_name": "张三", "date": "2026-12-04"},
        "output": str(OUT / "filled.docx"),
    })
    step("表格追加行", "word_fill_table", {
        "path": str(docx),
        "table": ["编号", "名称"],
        "rows": [["3", "丁物料", 30]],
        "mode": "append",
        "output": str(OUT / "table_filled.docx"),
    })
    step("文字替换(正文)", "word_edit", {
        "path": str(OUT / "table_filled.docx"),
        "operation": "replace",
        "find": "甲关键词",
        "replace": "乙关键词",
        "output": str(OUT / "edited.docx"),
    })
    step("插入段落", "word_edit", {
        "path": str(OUT / "edited.docx"),
        "operation": "insert_paragraph",
        "selector": "附录正文。",
        "text": "插入的新段落。",
        "position": "after",
        "output": str(OUT / "inserted.docx"),
    })
    step("删除段落", "word_edit", {
        "path": str(OUT / "inserted.docx"),
        "operation": "delete_paragraph",
        "selector": 0,
        "output": str(OUT / "deleted.docx"),
    })
    step("抽 Markdown", "word_extract_markdown", {
        "path": str(OUT / "deleted.docx"),
        "output": str(OUT / "extract.md"),
    })
    step("整篇生成 blocks", "word_create", {
        "output": str(OUT / "created.docx"),
        "blocks": [
            {"type": "heading", "level": 1, "text": "生成文档"},
            {"type": "paragraph", "text": "正文段落一。"},
            {"type": "list", "items": ["条目一", "条目二"], "ordered": True},
            {"type": "table", "headers": ["A", "B"], "rows": [[1, 2], [3, 4]]},
            {"type": "code", "text": "print('hi')"},
        ],
    })
    step("Markdown 转 docx", "word_markdown", {
        "output": str(OUT / "md.docx"),
        "markdown": "# 标题\n\n段落 with **粗体** and `code`。\n\n- 无序一\n- 无序二\n\n| 列A | 列B |\n| --- | --- |\n| 1 | 2 |\n",
    })
    step("插入图片", "word_insert_image", {
        "path": str(OUT / "md.docx"),
        "image": str(OUT / "diagram.png"),
        "caption": "图 1 示意图",
        "output": str(OUT / "with_image.docx"),
    })

    # ---------- Excel ----------
    step("inspect 结构", "excel_inspect", {"path": str(xlsx)})
    step("按表头读 5 行", "excel_read", {
        "path": str(xlsx), "sheet": "数据", "header_row": 1,
        "columns": ["编号", "名称", "金额"],
    })
    step("按区域读 3 行", "excel_read", {
        "path": str(xlsx), "sheet": "数据", "range": "A2:C4",
    })
    step("数据画像", "excel_profile", {"path": str(xlsx), "sheet": "数据"})
    step("按表头写行", "excel_write_rows", {
        "path": str(xlsx), "sheet": "数据",
        "rows": [{"编号": "0004", "名称": "丁物料", "金额": 400.25}],
        "output": str(OUT / "rows.xlsx"),
        "as_text": False,
    })
    step("写区域(前导零)", "excel_write_range", {
        "path": str(OUT / "rows.xlsx"), "sheet": "空表",
        "anchor": "D2",
        "rows": [["0007"], [123], ["文本"]],
        "as_text": True,
        "output": str(OUT / "range.xlsx"),
    })
    step("结构编辑:新增sheet", "excel_edit", {
        "path": str(OUT / "range.xlsx"), "operation": "add_sheet",
        "name": "新增表", "output": str(OUT / "added.xlsx"),
    })
    step("结构编辑:插两行", "excel_edit", {
        "path": str(OUT / "added.xlsx"), "sheet": "数据",
        "operation": "insert_rows", "at": 2, "count": 2,
        "output": str(OUT / "inserted_rows.xlsx"),
    })
    step("结构编辑:删一列", "excel_edit", {
        "path": str(OUT / "inserted_rows.xlsx"), "sheet": "数据",
        "operation": "delete_columns", "at": "C",
        "output": str(OUT / "del_col.xlsx"),
    })
    step("格式写入", "excel_format", {
        "path": str(OUT / "del_col.xlsx"), "sheet": "数据",
        "range": "A1:B1", "bold": True, "fill": "FFF2CC",
        "horizontal": "center", "border": "thin",
        "output": str(OUT / "formatted.xlsx"),
    })
    step("导出 CSV", "excel_export_csv", {
        "path": str(OUT / "formatted.xlsx"), "sheet": "数据",
        "output": str(OUT / "export.csv"),
    })
    step("导入 CSV", "excel_import_csv", {
        "input": str(OUT / "export.csv"),
        "output": str(OUT / "imported.xlsx"),
        "sheet": "导入表",
    })
    step("新建工作簿", "excel_create", {
        "output": str(OUT / "created.xlsx"),
        "sheets": [{
            "name": "新建表",
            "headers": ["项目", "值"],
            "rows": [["甲", 1], ["乙", 2]],
            "freeze": "A2", "autofilter": True,
            "widths": {"项目": 12},
        }],
    })

    (OUT / "records.json").write_text(
        json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    ok = sum(1 for r in records if r["exit"] == 0)
    print(f"\n共 {len(records)} 步，成功 {ok}，失败 {len(records) - ok}")


if __name__ == "__main__":
    main()
