---
name: excel-workbooks
description: 用命令行工具处理 Excel 工作簿：检查结构、读取样本、新建、按模板写行、局部写区域。触发词：Excel、xlsx、表格、模板、测试用例表、数据导出。
---

# Excel 工作簿

用本插件 `cli/office.py` 处理 xlsx。只做基础读写，数据口径由用户决定；不支持 `.xls`、`.xlsm`。

## 调用方式

脚本在 `${CLAUDE_PLUGIN_ROOT}/cli/office.py`。

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/cli/office.py excel_inspect --json '{"path":"/abs/a.xlsx"}'
python3 ${CLAUDE_PLUGIN_ROOT}/cli/office.py list                  # 命令清单
python3 ${CLAUDE_PLUGIN_ROOT}/cli/office.py schema excel_read     # 参数 schema
```

参数用 `--json '<JSON>'`、`--args-file <文件>`，或不传时从 stdin 读。成功写 JSON 到 stdout；`--pretty` 格式化输出。退出码 0 成功、2 参数或环境错误、1 执行错误，错误写 stderr。

## 读取规则

- 读取数据前先取得用户授权，说明用途。
- `excel_inspect` 默认只看 5 行，`excel_read` 默认 5 行。
- 全量读取需用户明确同意后放大 `limit`；只取需要的列与区域。
- 使用 `excel_inspect` 先确认 sheet、表头行、合并区域与原型行。

## 输出位置

交付物写到 `~/docs/<项目名称>/<日期>/<文件名>.xlsx`。日期用当天，格式 `YYYY-MM-DD`；目录不存在先建。

## 选命令

| 任务 | 命令 |
| --- | --- |
| 看结构、表头与样例行 | `excel_inspect` |
| 按表头或区域取数 | `excel_read` |
| 新建工作簿 | `excel_create` |
| 按模板写数据行 | `excel_write_rows` |
| 局部回填、单格修改 | `excel_write_range` |
| 增删改复制 sheet、插删行列 | `excel_edit` |
| 导出 CSV 或 TSV | `excel_export_csv` |
| 导入 CSV 或 TSV | `excel_import_csv` |
| 设置字体、边框、列宽等格式 | `excel_format` |
| 统计空值、类型与重复 | `excel_profile` |

流程：`excel_inspect` 确认表头行与原型行；`excel_write_rows` 写入；再用 `excel_inspect` 与 `excel_read` 读回验证。

## 写入注意

- `excel_write_rows` 默认从表头下一行开始写，**会就地覆盖既有数据行**；工具会在 `warnings` 里提示覆盖。要追加到末尾，先 `excel_read` 或 `excel_profile` 看数据末行，再显式传 `start_row`。
- 原地写默认生成 `.bak`；不要关闭 `backup`，除非用户明确要求。
- `excel_edit` 不能自动调整的合并区域与公式会写入 `warnings`，要原样报告。
- `excel_import_csv` 默认按文本写入，保留前导零。

## 公式与样式

- `excel_read` 传 `include_formulas: true`（需 `data_only: true`）时，公式单元格返回 `{formula, value}`，`value` 是缓存值，未计算过的公式可能为空；判断公式是否生效不要只看 `value`。
- `excel_write_range` 写 `=` 开头的字符串是写公式，openpyxl 不计算公式，工具会在 `warnings` 提示；需要刷新计算值用宿主侧的重算能力。
- `excel_inspect` 的 `sample_row_styles` 给出前 3 行每格的字体、填充、边框与对齐摘要，用来确认表头行与原型行。

## 数据规则

- 重复、空值、类型混杂只报告，不自行去重、合并或取第一条。
- 表头重复、列缺失、行宽不足按工具返回的错误或 `warnings` 原样报告。
- 长编码、前导零用 `as_text: true`，避免变科学计数法。
- 含形状、文本框或 VBA 的工作簿，工具默认拒写。先报告对象类型与数量，用户同意后再传 `force_loss: true`，并在结果里说明丢失项。
- `excel_profile` 默认统计全部数据行。大表先传 `max_rows` 限制行数；超出会报错，不要靠调大上限绕过确认。

## 验证

写入后读回，报告行数、表头行、`.bak` 路径与 `warnings`。失败原样报告，不改数据口径。
