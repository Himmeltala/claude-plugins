# 页面操作配方（通用）

工具名是原始工具名，完整名称是 `mcp__plugin_browser_chromium__<工具名>`。

## 筛选

```
browser_select { labelText: "状态", optionText: "启用" }
browser_click { text: "查询" }
browser_wait_for { text: "共" }
```

读取总数：

```js
(() => { const m=document.body.innerText.match(/共\s*(\d+)\s*条|Total\s*(\d+)|(\d+)\s*条/); return m ? (m[1]||m[2]||m[3]) : null })()
```

## 分页

```
browser_next_page {}
browser_wait_for { text: "2" }
```

也可点击页码元素：

```
browser_click { selector: "[aria-label='第 2 页'], .pagination-item-2" }
```

## 弹窗

```
browser_click { text: "新增" }
browser_wait_for { selector: "[role=dialog], .modal, .el-dialog" }
browser_type { selector: "[role=dialog] input[name='name']", text: "TEST-001" }
browser_click { selector: "[role=dialog] button[type=submit]" }
```

## 文件上传

```
browser_upload { selector: "input[type=file]", filePath: "/tmp/data.xlsx" }
```

隐藏 input 也可以设置；组件通常监听 change 事件。

## 登录态

```
browser_navigate { url: "http://host/login" }
browser_eval { expression: "fetch('/api/login',{method:'POST',...}).then(r=>r.json())" }
browser_set_storage { type: "local", key: "token", value: "..." }
browser_navigate { url: "http://host/app" }
```

前端框架不同，存储键也不同；先 `browser_eval` 查看 `Object.keys(localStorage)` / `sessionStorage`。

## 图表

- 等容器出现：`browser_wait_for { selector: "canvas, svg" }`
- 读轴文字：`browser_eval { expression: "[...document.querySelectorAll('svg text')].map(t=>t.textContent)" }`
- 点击图形不稳时，用页面组件实例或图形库事件，不要反复试坐标

## 常见坑

- SPA 首屏慢，条件等待优先，固定等待兜底
- iframe/微前端：确认操作的是目标 document
- 弹窗挂载位置不固定，selector 限定弹窗容器
- 点击后先等数据变化再截图
