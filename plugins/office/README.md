# office

Word、Excel 与 PDF 命令行工具。提供基础接口，避免每次为写文档重写脚本；特殊排版与数据规则仍由 AI 按需写脚本。

## 组件

| 组件 | 类型 | 作用 |
|---|---|---|
| `excel-workbooks` | 技能 | Excel 任务选命令、调用方式、读取授权、数据规则与丢失检查 |
| `word-documents` | 技能 | Word 任务选命令、调用方式、读取授权、输出路径与边界 |
| `pdf-documents` | 技能 | PDF 转 Markdown 的调用方式、读取授权、页码定位与扫描件边界 |
| `cli/office.py` | 命令 | 列出命令、查看参数 schema、调用 Word、Excel 与 PDF 命令 |

## 安装

依赖：

- Python 3.9 及以上（本机 3.13）
- python-docx 1.2.0
- openpyxl 3.1.5
- Pillow（保留 xlsx 图片时需要）
- pdfplumber 0.11.11（PDF 抽取，自动带 pdfminer.six）

不需要 MCP SDK。安装插件前先确认依赖：

```bash
python3 -c "import docx, openpyxl, PIL, pdfplumber; print('ok')"
```

缺依赖时脚本启动即退出，stderr 写明缺的是 Word、Excel 还是 PDF；不会带病提供半个功能集。

```bash
claude plugin install office@himmeltala-claude-plugins
```

项目级安装（`-s project`）与更新方式见仓库根目录的 `README.md`。

## 使用

脚本是插件根目录下的 `cli/office.py`：

```bash
python3 cli/office.py list                  # 命令清单
python3 cli/office.py schema word_create    # 某个命令的参数 schema
python3 cli/office.py word_inspect --json '{"path":"/abs/a.docx"}'
python3 cli/office.py excel_read --args-file args.json --pretty
```

参数来源优先级：`--args-file` > `--json` > stdin。成功时结果 JSON 写到 stdout；`--pretty` 格式化输出。退出码 0 成功、2 参数或环境错误、1 执行错误，错误写 stderr。

## 命令

| 命令 | 用途 |
| --- | --- |
| `word_inspect` | 查看 docx 结构：样式、标题大纲（带段落序号）、表格、节、页眉页脚、属性 |
| `word_create` | 新建 docx：封面、标题、段落、列表、表格、代码、图片、目录 |
| `word_markdown` | Markdown 转 docx |
| `word_fill_placeholders` | 替换正文、表格、页眉页脚中的占位符 |
| `word_fill_table` | 按序号或表头定位表格，替换或追加数据行 |
| `word_edit` | 编辑已有文档：替换文字、插入或删除段落（支持 `match=contains` 包含匹配）、删除表格 |
| `word_insert_image` | 向已有文档追加图片与图注，文末或指定段落后 |
| `word_extract_markdown` | 按文档顺序把正文抽取为 Markdown 文件 |
| `pdf_extract_markdown` | 按页把 PDF 抽取为 Markdown 文件，带页码注释、标题层级与表格；扫描件需先 OCR |
| `excel_inspect` | 查看 xlsx 结构：sheet、维度、合并、列宽、样例行与样例行样式 |
| `excel_read` | 按区域或表头读取数据，默认 5 行；`include_formulas` 让公式单元格返回 `{formula, value}` |
| `excel_create` | 新建工作簿，含表头样式、列宽、冻结、筛选、合并 |
| `excel_write_rows` | 按模板表头写数据行，保留原型样式与行高 |
| `excel_write_range` | 从锚点写二维数组，只写值 |
| `excel_edit` | 编辑已有工作簿：增删改复制 sheet、插入或删除行列 |
| `excel_export_csv` | 把 sheet 全量导出为 CSV 或 TSV；可选 `max_rows` 行数上限 |
| `excel_import_csv` | 把 CSV 或 TSV 导入为新的 sheet，默认按文本保留前导零 |
| `excel_format` | 给区域写字体、填充、数字格式、对齐、边框、列宽与行高 |
| `excel_profile` | 统计行列数、空值、类型、distinct 与整行重复，只回计数；可设 `max_rows` 上限 |

## 实现

```
cli/
  common.py       参数校验、FileTarget、原子保存
  word/           inspect / blocks / markdown / template / edit / extract / insert_image
  excel/          inspect / create / write / edit / csv / format
  pdf/            extract（按页抽取 Markdown，含标题与表格）
  log.py          JSON Lines 日志、脱敏与轮转
  runner.py       注册表、执行、日志与异常边界
  office.py       CLI 入口
```

每个能力一个模块，schema 在 `registry.py`，操作枚举与 handler 共用 `constants.py`。参数错误原样返回；未预期异常只回通用文案，traceback 进 stderr。

开发约定：

- `registry.py` 是命令清单唯一事实源。增删命令后，同步 README 与三个 SKILL.md 的表格。
- 入口固定为 `cli/office.py`。`cli/` 内用顶层导入（如 `import common`），依赖脚本目录进入 `sys.path`；不要从其他位置导入，也不要移动入口。
- 写入后的验证由调用方读回完成，服务端不缓存文档内容。

## 日志

默认写 `~/.local/state/claude-office/office.log`，JSON Lines，按 5MB × 3 个文件轮转，权限 600。

- `OFFICE_LOG`：换日志路径。
- `OFFICE_LOG_LEVEL=debug`：额外记参数与 warnings；仍会脱敏 `password`、`token`、`Authorization` 等字段。
- 默认只记元数据：命令名、path/output、耗时、warnings 数量、isError、异常类型与消息。不记文档内容、表格数据或读取结果。

## 安全约定

- 读取默认取 3 到 5 条样本，全量读取需用户明确同意。
- 覆盖已有文件前生成 `.bak`，写入采用同目录临时文件加原子替换。
- 含形状、文本框或 VBA 的 xlsx 默认拒写；`force_loss` 才允许丢失。
- `excel_write_rows` 从表头下一行开始写会就地覆盖既有数据，命令在 `warnings` 提示；追加须显式 `start_row`。
- 写 `=` 开头的公式、导出/导入带 BOM 的 CSV、公式读回等场景都在 `warnings` 说明后果，由调用方决定。
- 不支持 `.doc`、`.xls`、`.xlsm`、PPT。
- PDF 只处理带文本层的文件；扫描件返回 `warnings` 或无结果错误，需先用 OCR 转出文本层。表格识别依赖 PDF 自身网格，跨列合并等复杂版面可能拆列不准。
- 模板深度定制（清正文续写、自动编号、修订记录表、复杂页眉页脚）写专用脚本。
