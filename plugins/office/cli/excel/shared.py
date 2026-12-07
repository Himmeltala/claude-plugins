# @Author: Himmeltala
# @Date: 2026-12-02 09:43:25
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:52:41
# @FilePath: \plugins\office\cli\excel\shared.py
# @Description: 工作簿打开、单元格取值与通用校验辅助。

from __future__ import annotations
import zipfile
from datetime import date, datetime, time
from pathlib import Path
from xml.etree import ElementTree

from openpyxl import load_workbook
from openpyxl.styles import Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.utils.cell import range_boundaries

import common

try:
    from PIL import Image  # noqa: F401
    HAS_PILLOW = True
except ImportError:
    HAS_PILLOW = False


THIN_SIDE = Side(style="thin", color="BFBFBF")


CELL_BORDER = Border(left=THIN_SIDE, right=THIN_SIDE, top=THIN_SIDE, bottom=THIN_SIDE)


def _open(path, data_only: bool = False):
    if not path.is_file():
        raise common.ToolError(f"文件不存在：{path}")
    try:
        return load_workbook(str(path), data_only=data_only)
    except Exception as exc:
        raise common.ToolError(f"无法读取 xlsx：{exc}") from exc


def _cell_value(value):
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def header_names(values, start_column=1) -> list:
    names = []
    for index, value in enumerate(values):
        if value is None or str(value).strip() == "":
            names.append(get_column_letter(start_column + index))
        else:
            names.append(str(value).strip())
    return names


def _resolve_sheet(workbook, selector):
    if selector is None:
        return workbook.worksheets[0]
    if isinstance(selector, int) and not isinstance(selector, bool):
        if selector < 0 or selector >= len(workbook.worksheets):
            raise common.ToolError(
                f"sheet 序号超出范围：{selector}，共 {len(workbook.worksheets)} 个"
            )
        return workbook.worksheets[selector]
    if isinstance(selector, str):
        if selector not in workbook.sheetnames:
            raise common.ToolError(
                f"没有 sheet：{selector}，现有：{'、'.join(workbook.sheetnames)}"
            )
        return workbook[selector]
    raise common.ToolError("sheet 必须是名称或序号")


def _parse_range(ref: str):
    try:
        return range_boundaries(ref)
    except Exception as exc:
        raise common.ToolError(f"范围格式不正确：{ref}") from exc


def _ensure_xlsx(path: Path) -> None:
    if path.suffix.lower() != ".xlsx":
        raise common.ToolError(f"只支持 .xlsx 文件：{path.name}")


def detect_lossy_parts(path: Path) -> dict:
    path = Path(path)
    result = {"shapes": 0, "vba": False, "images": 0}
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            result["vba"] = "xl/vbaProject.bin" in names
            result["images"] = sum(1 for name in names if name.startswith("xl/media/"))
            for name in names:
                if not (name.startswith("xl/drawings/") and name.endswith(".xml")):
                    continue
                try:
                    root = ElementTree.fromstring(archive.read(name))
                except ElementTree.ParseError:
                    continue
                for element in root.iter():
                    if not isinstance(element.tag, str):
                        continue
                    local = element.tag.rsplit("}", 1)[-1]
                    if local in ("sp", "cxnSp", "graphicFrame"):
                        result["shapes"] += 1
    except zipfile.BadZipFile as exc:
        raise common.ToolError(f"不是有效的 xlsx：{exc}") from exc
    return result


def check_lossy(path: Path, force_loss: bool) -> list:
    parts = detect_lossy_parts(path)
    losses = []
    if parts["shapes"]:
        losses.append(f"形状或文本框 {parts['shapes']} 个")
    if parts["vba"]:
        losses.append("VBA 工程")
    if parts["images"] and not HAS_PILLOW:
        losses.append(f"图片 {parts['images']} 个（未安装 Pillow）")
    if losses and not force_loss:
        raise common.ToolError(
            "工作簿含无法保留的内容：" + "、".join(losses)
            + "；确认后可传 force_loss=true"
        )
    return losses if force_loss else []


def _row_values(worksheet, row_index: int) -> list:
    return list(next(
        worksheet.iter_rows(
            min_row=row_index,
            max_row=row_index,
            values_only=True,
        ),
        (),
    ))
