# 查询结果证据截图

把查询结果发给别人（缺陷评论、测试记录、分析文档）需要截图时，按本规范。

## 规则

1. **一条查询一张图**。不要把多个查询拼在一张图里，不要做"标题 + 说明 + 表格"的合成页。
2. **干净网格**。只保留数据库客户端风格的内容：顶部一个表名标签（`表名 @库名 (主机:端口)`），下面是字段表头和结果行。不要图内标题、不要说明文字。
3. **标注 = 画框，不是写字**。在干净截图上用红框圈住关键行或关键值，截图目标选 `id="mark"` 元素；不编号、不加文字。不要往 HTML 里塞"某某问题"之类的文字。
4. 文字说明放评论/文档正文，简短一句；图里只有数据。
5. 查询结果默认已脱敏，截图直接用返回行；确需原值才加 `--raw`，这类结果不要截图外发。

## 流程

1. `query` / `execute` 拿到结果行。
2. 用插件根 `cli/db_query_shot.py` 生成 HTML（JSON 指定 tab、columns、rows、mark、theme、out；theme 为 dark 或 light，默认 dark）。
3. 用浏览器打开 `file://...html`。
4. 整页截图，按 `#mark` 元素位置画红框，保存 PNG。
5. 上传/嵌入时每张图单独引用。

## 生成器

`<插件根>/cli/db_query_shot.py`，参数用 `--json '<JSON>'` 或 `--args-file <文件>`，成功返回 `{"ok": true, "out": "...html"}`：

```bash
python3 -I <插件根>/cli/db_query_shot.py render --json '{"tab":"tb_ammo_history @scwlw20261201 (11.1.101.80:7012)","columns":["direction","stockState","allocationId","COUNT(*)"],"rows":[[1,1,1201,20]],"mark":0,"out":"/tmp/query.html"}'
```

spec 示例：

```json
{
  "tab": "tb_ammo_history @scwlw20261201 (11.1.101.80:7012)",
  "columns": ["direction", "stockState", "allocationId", "COUNT(*)"],
  "rows": [[1, 1, 1201, 20]],
  "mark": 0,
  "out": "/tmp/query.html"
}
```

样式模板见 `<插件根>/cli/db_query_shot_template.html`，可直接改成其他字段。
