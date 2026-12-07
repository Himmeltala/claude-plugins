#!/usr/bin/env python3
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
  "out": "/path/to/query.html"
}
"""
import json
import sys

CSS = '''
  body { font-family: "Noto Sans CJK SC", "Noto Sans CJK TC", sans-serif; margin: 0; background: #eceff3; color: #222; }
  .tabbar { background: #e3e7ec; border-bottom: 1px solid #b9c2cc; padding: 4px 0 0 8px; font-size: 12px; }
  .tab { display: inline-block; background: #fff; border: 1px solid #b9c2cc; border-bottom: none; padding: 4px 12px; margin-right: 2px; color: #333; }
  .wrap { padding: 10px; background: #fff; }
  table { border-collapse: collapse; font-size: 13px; background: #fff; }
  th { background: #f4f6f8; border: 1px solid #ccd4dd; font-weight: normal; color: #333; padding: 4px 12px; text-align: left; }
  td { border: 1px solid #e3e8ee; padding: 3px 12px; white-space: nowrap; }
  tr:nth-child(even) td { background: #fbfcfe; }
'''


def render(spec):
    head = "".join(f"<th>{c}</th>" for c in spec["columns"])
    rows = []
    mark = spec.get("mark")
    for i, row in enumerate(spec["rows"]):
        rid = ' id="mark"' if mark == i else ""
        cells = "".join(f"<td>{v}</td>" for v in row)
        rows.append(f"<tr{rid}>{cells}</tr>")
    return f'''<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8"><style>{CSS}</style></head>
<body>
  <div class="tabbar"><span class="tab">{spec["tab"]}</span></div>
  <div class="wrap"><table><tr>{head}</tr>{''.join(rows)}</table></div>
</body></html>'''


if __name__ == "__main__":
    spec = json.load(open(sys.argv[1], encoding="utf-8"))
    open(spec["out"], "w", encoding="utf-8").write(render(spec))
    print("written:", spec["out"])
