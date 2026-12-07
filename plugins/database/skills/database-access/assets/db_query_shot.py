#!/usr/bin/env python3

# @Author: Himmeltala
# @Date: 2026-12-07 16:05:31
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:21:08
# @FilePath: \plugins\database\skills\database-access\assets\db_query_shot.py
# @Description: 数据库查询结果截图页生成器，按 JSON 规格输出 Navicat 风格 HTML。

"""数据库查询结果截图页生成器。

一条查询一张图，Navicat 风格网格。
用法:
  python3 db_query_shot.py spec.json

spec.json:
{
  "tab": "tb_ammo_history @scwlw20261201 (11.1.101.80:7012)",
  "columns": ["id", "direction", "COUNT(*)"],
  "rows": [[272, 1, 20]],
  "mark": 0,          # 需要红框的行下标(可选)，截图时用 selector #mark
  "theme": "dark",    # 主题(可选)，dark 或 light，默认 dark
  "out": "/path/to/query.html"
}
"""
import json
import sys

CSS = '''
  html {
    color-scheme: dark;
    --page-bg: #1e1f22;
    --tabbar-bg: #2b2d31;
    --tabbar-border: #3c4048;
    --tab-bg: #26282c;
    --tab-border: #3c4048;
    --tab-color: #d4d4d8;
    --wrap-bg: #26282c;
    --th-bg: #2f3136;
    --th-border: #464a54;
    --th-color: #e4e4e7;
    --td-border: #35373c;
    --row-even: #2a2c31;
    --text: #d4d4d8;
  }
  html[data-theme="light"] {
    color-scheme: light;
    --page-bg: #eceff3;
    --tabbar-bg: #e3e7ec;
    --tabbar-border: #b9c2cc;
    --tab-bg: #fff;
    --tab-border: #b9c2cc;
    --tab-color: #333;
    --wrap-bg: #fff;
    --th-bg: #f4f6f8;
    --th-border: #ccd4dd;
    --th-color: #333;
    --td-border: #e3e8ee;
    --row-even: #fbfcfe;
    --text: #222;
  }
  body { font-family: "Noto Sans CJK SC", "Noto Sans CJK TC", sans-serif; margin: 0; background: var(--page-bg); color: var(--text); }
  .tabbar { background: var(--tabbar-bg); border-bottom: 1px solid var(--tabbar-border); padding: 4px 0 0 8px; font-size: 12px; }
  .tab { display: inline-block; background: var(--tab-bg); border: 1px solid var(--tab-border); border-bottom: none; padding: 4px 12px; margin-right: 2px; color: var(--tab-color); }
  .wrap { padding: 10px; background: var(--wrap-bg); }
  table { border-collapse: collapse; font-size: 13px; background: var(--wrap-bg); }
  th { background: var(--th-bg); border: 1px solid var(--th-border); font-weight: normal; color: var(--th-color); padding: 4px 12px; text-align: left; }
  td { border: 1px solid var(--td-border); padding: 3px 12px; white-space: nowrap; }
  tr:nth-child(even) td { background: var(--row-even); }
'''


def render(spec):
    head = "".join(f"<th>{c}</th>" for c in spec["columns"])
    rows = []
    mark = spec.get("mark")
    for i, row in enumerate(spec["rows"]):
        rid = ' id="mark"' if mark == i else ""
        cells = "".join(f"<td>{v}</td>" for v in row)
        rows.append(f"<tr{rid}>{cells}</tr>")
    theme = spec.get("theme", "dark")
    if theme not in ("dark", "light"):
        theme = "dark"
    return f'''<!DOCTYPE html>
<html lang="zh-CN" data-theme="{theme}"><head><meta charset="UTF-8"><style>{CSS}</style></head>
<body>
  <div class="tabbar"><span class="tab">{spec["tab"]}</span></div>
  <div class="wrap"><table><tr>{head}</tr>{''.join(rows)}</table></div>
</body></html>'''


if __name__ == "__main__":
    spec = json.load(open(sys.argv[1], encoding="utf-8"))
    open(spec["out"], "w", encoding="utf-8").write(render(spec))
    print("written:", spec["out"])
