# browser

通用无头浏览器插件，提供 Chromium MCP 与操作配方，不绑定具体系统或前端框架。

## 包含

- Skill `headless-browser`：启动、定位、截图、登录态与常见页面套路
- MCP `chromium`：导航、点击、输入、下拉、翻页、等待、截图、滚动、上传、写存储

## 使用

```
/plugin install browser@himmeltala-claude-plugins
```

浏览器 MCP 默认 `/usr/bin/chromium`，可用 `CHROMIUM_BIN`、`BROWSER_PROFILE`、`BROWSER_PORT` 覆盖。`BROWSER_PORT`（默认 9444）是起始端口，被占用时自动顺延到空闲端口；profile 按端口隔离为 `<BROWSER_PROFILE>-<端口>`，多会话可并行。

一个 MCP 服务共用一个 Chromium 进程，每次 `browser_launch` 新建一个隔离浏览器上下文并返回 `instanceId`。不同实例的 cookie、localStorage、sessionStorage 互不可见，登录态各管各的，适合同一会话内多个代理用不同账号并行测试。不同实例的工具调用并行执行，同一实例内串行。`port` 只在创建进程时生效，进程已存在时忽略并返回实际端口。

除 `browser_launch` 外，工具都可传 `instanceId`：只有一个实例时可省略，多个实例时必须传，否则报错并列出实例号。`browser_close` 传 `instanceId` 只关该实例，传 `all: true` 关闭全部并结束 Chromium 进程；关闭实例会立即中止该实例未完成的调用。

## 工具

`browser_launch`、`browser_navigate`、`browser_click`、`browser_type`、`browser_select`、`browser_next_page`、`browser_wait_for`、`browser_text`、`browser_eval`、`browser_screenshot`、`browser_screenshot_marked`、`browser_scroll`、`browser_upload`、`browser_set_storage`、`browser_save_storage`、`browser_load_storage`、`browser_target`、`browser_close`

- `browser_navigate` 支持 `timeoutMs`，慢页面超时后停止加载并返回 `timedOut: true`
- `browser_eval` 结果超过 20000 字符时返回 `preview`，`maxChars: 0` 可关闭截断
- `browser_save_storage` / `browser_load_storage` 保存与恢复所传实例的 Cookie、localStorage、sessionStorage，跨启动复用登录态

### 截图标注

`browser_screenshot_marked` 截图时在目标元素上画红框并在框旁写文字，适合多端数值对比、问题定位取证。标注层截图后自动移除，不改页面。

```json
{
  "path": "/tmp/compare.png",
  "crop": "marks",
  "margin": 24,
  "marks": [
    { "selector": "tbody tr:nth-child(1)", "label": "26030 中国：24772", "pad": 6 },
    { "text": "辽宁省", "label": "辽宁 7345 ÷ 7462 = 98%", "color": "#ff0000" },
    { "rect": { "x": 300, "y": 400, "w": 500, "h": 200 }, "label": "图表区域" },
    { "text": "13800000000", "label": "手机号", "mask": true }
  ],
  "fullPage": false
}
```

- `selector`、`text`、`rect` 三选一；`text` 按可见文字找最内层元素，`rect` 用文档坐标
- 自动加 ①②③ 编号，返回 `legend` 可直接写进报告；`numbered: false` 关闭
- `label` 为框旁文字，`color` 默认 `#ff0000`，`pad` 默认 4
- `mask: true` 黑底加模糊，用于手机号、身份证等脱敏
- `crop: "marks"` 只截标记区域，`margin` 控制留白
- 默认输出 png；传 `format: "jpeg"` 才用 `quality`
