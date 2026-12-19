---
name: word-documents
description: 用命令行工具生成或修改 Word 文档：检查结构、整篇生成、Markdown 转 docx、占位符填充、表格填充。触发词：Word、docx、文档、手册、报告、说明书、通知、模板填充。
---

# Word 文档

用本插件 `cli/office.py` 处理 docx。基础排版交给工具，特殊模板排版写专用脚本；只处理 `.docx`，不支持 `.doc`。

## 调用方式

脚本在 `${CLAUDE_PLUGIN_ROOT}/cli/office.py`。

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/cli/office.py word_inspect --json '{"path":"/abs/a.docx"}'
python3 ${CLAUDE_PLUGIN_ROOT}/cli/office.py list                 # 命令清单
python3 ${CLAUDE_PLUGIN_ROOT}/cli/office.py schema word_create    # 参数 schema
```

参数用 `--json '<JSON>'`、`--args-file <文件>`，或不传时从 stdin 读。成功写 JSON 到 stdout；`--pretty` 格式化输出。退出码 0 成功、2 参数或环境错误、1 执行错误，错误写 stderr。

## 读取规则

- 读取正文前先取得用户授权，说明用途。
- 默认只用 `word_inspect` 看结构，不传 `include_text`。
- 需要正文时传 `include_text: true`，`max_paragraphs` 取 3 到 5 条样本；要更多先说明并再次确认。
- 表格样例 `max_table_rows` 保持 5 以内。

## 输出位置

交付物写到 `~/docs/<项目名称>/<日期>/<文件名>.docx`。日期用当天，格式 `YYYY-MM-DD`；目录不存在先建。工具只接收路径，不判断项目归属。

## 选命令

| 任务 | 命令 |
| --- | --- |
| 先看模板或已有文档 | `word_inspect` |
| 从零生成整篇 | `word_create` |
| 已有 Markdown | `word_markdown` |
| 模板换文字 | `word_fill_placeholders` |
| 模板换表格数据 | `word_fill_table` |
| 改已有文档的文字或段落 | `word_edit` |
| 给已有文档补图片/图注 | `word_insert_image` |
| 把已有文档抽成 Markdown | `word_extract_markdown` |

流程：先 `word_inspect` 看模板；按任务选写入工具；写完再 `word_inspect` 读回验证。

## 常用参数

- `word_fill_placeholders` 默认替换 `{{key}}`，`strict` 控制缺失键是否报错；正文、表格、页眉页脚都会处理。
- `word_fill_table` 按表格序号或表头文字定位，`mode` 选替换或追加，保留原型行样式与行高。
- `word_edit` 的替换按字面写入，正则模式也不展开反向引用；`selector` 为正文段落序号（从 0 开始，可用 `word_inspect` 大纲里的 `index`）或段落文本。多行段落用全文匹配会失败时，传 `match: "contains"` 按包含匹配，命中多段会报错，此时改用段落序号。
- `word_create` 常用块类型：`cover`、`heading`、`paragraph`、`list`、`table`、`code`、`image`、`page_break`、`toc`。标题不自动编号，需要编号时写进文本。

## 基础接口边界

以下超出基础接口，写专用 python-docx 脚本，并向用户说明原因：

- 打开公司模板、清空正文后续写，延续模板编号与目录书签。
- 封面 Logo、多级自动编号、修订记录表、复杂页眉页脚。
- 文本框、脚注、域代码计算。

目录是 TOC 域，Word 首次打开会提示更新。图片必须本地存在。

## 验证

写入后读回，报告生成路径、段落数、表格数、图片数与替换次数。失败原样报告错误，不静默改业务规则。
