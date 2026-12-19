---
name: pdf-documents
description: 用命令行工具把 PDF 抽取为 AI 易读的 Markdown：按页输出、页码注释、标题层级与表格。触发词：PDF、pdf、pdf转markdown、PDF 提取文字、PDF 转 md、扫描件、安全报告、合同扫描、报告转换。
---

# PDF 文档

用本插件 `cli/office.py` 把带文本层的 PDF 转成 Markdown。只做抽取，不生成、不编辑 PDF。

## 调用方式

脚本在 `${CLAUDE_PLUGIN_ROOT}/cli/office.py`。

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/cli/office.py pdf_extract_markdown --json '{"path":"/abs/a.pdf","output":"/abs/a.md"}'
python3 ${CLAUDE_PLUGIN_ROOT}/cli/office.py list                          # 命令清单
python3 ${CLAUDE_PLUGIN_ROOT}/cli/office.py schema pdf_extract_markdown    # 参数 schema
```

参数用 `--json '<JSON>'`、`--args-file <文件>`，或不传时从 stdin 读。成功写 JSON 到 stdout；`--pretty` 格式化输出。退出码 0 成功、2 参数或环境错误、1 执行错误，错误写 stderr。

## 读取规则

- 转换前先取得用户授权，说明用途；工具会读整份 PDF。
- 先问清是否需要全篇，还是只要某几页。只要部分页时，转换全篇后按页码注释取段落，不要另写脚本重抽。
- 转换结果属于文档内容：写入文件后只在对话里报告摘要、页码与命中位置，不整段粘贴。

## 输出位置

交付物写到 `~/docs/<项目名称>/<日期>/<文件名>.md`。日期用当天，格式 `YYYY-MM-DD`；目录不存在先建。工具只接收路径，不判断项目归属。

## 参数

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `path` | 必填 | PDF 路径 |
| `output` | 必填 | Markdown 输出路径 |
| `password` | 无 | 加密 PDF 的打开密码 |
| `include_tables` | `true` | 抽取表格为 Markdown 表格 |
| `page_markers` | `true` | 每页插入 `<!-- page N -->` 注释 |
| `backup` | `true` | 覆盖已有 md 前生成 `.bak` |

返回 `path`、`output`、`pages`、`characters`、`headings`、`tables`、`warnings`。

## 流程

只有一个命令：`pdf_extract_markdown`。

1. 确认路径、用途与页码范围。
2. 调用命令。
3. 读回输出文件，确认页数与标题；报告摘要与目标页码的定位行号。

页码注释用于定位。用户问「第 14 页是什么问题」时，先转换，再按 `<!-- page 14 -->` 到下一页标记之间的内容回答。

## 边界

- 只处理带文本层的 PDF。扫描件、图片型 PDF 没有文字层，工具会报「PDF 未提取到文本或表格，可能是扫描件；需先 OCR 再转换」，不要伪造内容。此时向用户说明需要 OCR，并确认是否继续。
- 表格识别依赖 PDF 自身网格。合并单元格、无分隔线的栏位可能并进一格或错列；结果里的表格要按原版面核对后再引用。
- 不处理 PDF 生成、编辑、拆分、合并、加密、签名。这些写专用脚本，并向用户说明原因。
- 加密 PDF 只接受打开密码，不做口令破解。

## 验证

转换后读回 md：核对 `pages` 与实际页数、目标页是否有内容、标题层级是否合理、表格数是否与原文大致相符。`warnings` 原样报告。失败时报工具错误原文，不改写结论。
