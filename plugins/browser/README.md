# browser

通用浏览器插件：Chromium MCP（可选有头/无头）与站点 CLI/技能，不绑定具体系统或前端框架。

## 组件

| 组件 | 类型 | 作用 |
|---|---|---|
| `headless-browser` | 技能 | 导航、定位、截图、iframe、下载、弹窗、控制台、登录态与页面套路 |
| `chromium` | MCP | 导航、点击、输入、下拉、翻页、等待、截图、上传、存储、iframe、下载、弹窗、控制台与图片文字识别 |

## 安装

依赖 Node.js 22 及以上（MCP 与站点 CLI 使用内置 WebSocket/fetch）与 Chromium；OCR 另需 tesseract 与中文语言包。

```bash
command -v node chromium
claude plugin install browser@himmeltala-claude-plugins
```

项目级安装（`-s project`）与更新方式见仓库根目录的 `README.md`。

## 使用

浏览器默认 `/usr/bin/chromium`，可用 `CHROMIUM_BIN`、`BROWSER_PROFILE`、`BROWSER_PORT` 覆盖。`BROWSER_PORT`（默认 9444）是起始端口，被占用时自动顺延；profile 按端口隔离为 `<BROWSER_PROFILE>-<端口>`，多会话可并行。

`browser_launch` 支持 `headless`：默认 `true`；传 `false` 启动有头 Chromium，需要 `DISPLAY` 或 `WAYLAND_DISPLAY`，未设置时若存在 `/tmp/.X11-unix/X0` 自动使用 `:0`。有头/无头是进程级参数，同一进程内不能混用；切换模式先 `browser_close({all:true})` 再重新 launch。排查启动失败可设 `BROWSER_DEBUG=1`，把 Chromium stderr 打到 MCP 进程。

## MCP 内部结构

```
mcp/
  browser-server.mjs        入口：装配 manager、工具注册表与协议
  protocol.mjs              JSON-RPC 协议与参数校验
  core/
    config.mjs              环境变量、端口探测、实例号解析
    manager.mjs             进程、CDP 连接、实例/iframe/下载状态
    page-expr.mjs           注入页面的公共表达式片段
  lib/
    marks.mjs               截图标注的纯计算
    ocr.mjs                 tesseract 调用
  tools/
    index.mjs               能力模块装配与按实例分发
    navigation.mjs          导航、等待、按键、滚动
    tabs.mjs                页签切换与新建
    frames.mjs              iframe 列表与切换
    interaction.mjs         点击、输入、下拉、悬停、上传
    read.mjs                文本、JS、元素列表、控制台
    storage.mjs             cookie 与登录态
    media.mjs               截图、PDF、OCR
    runtime.mjs             下载与弹窗
    lifecycle.mjs           启动、关闭、环境信息
    definitions/            各工具的协议 schema
```

依赖方向：`tools → core`，工具只通过 manager 方法与实例状态交互，不直接持有进程或 WebSocket。

## 实例与并发

一个 MCP 服务共用一个 Chromium 进程。`browser_launch` 新建隔离实例并返回 `instanceId`，不同实例的 cookie、localStorage、sessionStorage 互不可见，适合同一会话内多账号并行测试；不同实例并行执行，同一实例内串行。

- `browser_launch`、`browser_close`、`browser_image_text`、`browser_info` 在实例之外调用；其余工具可传 `instanceId`，唯一实例时可省略，多个实例必须传。
- `browser_close` 传 `instanceId` 只关该实例，`all: true` 关闭全部并结束 Chromium 进程；关闭实例会立即中止其未完成的调用。
- `port` 只在创建进程时生效，进程已存在时忽略。

## 工具

| 类别 | 工具 |
|---|---|
| 实例与环境 | `browser_launch`、`browser_close`、`browser_info` |
| 导航与页签 | `browser_navigate`、`browser_new_page`、`browser_target` |
| 页面操作 | `browser_click`、`browser_hover`、`browser_key`、`browser_type`、`browser_select`、`browser_next_page`、`browser_scroll`、`browser_upload` |
| 等待 | `browser_wait_for`、`browser_wait_for_response` |
| 读取与诊断 | `browser_text`、`browser_eval`、`browser_find`、`browser_console` |
| 截图与导出 | `browser_screenshot`、`browser_screenshot_element`、`browser_screenshot_marked`、`browser_save_image`、`browser_pdf` |
| 登录态 | `browser_cookie`、`browser_set_storage`、`browser_save_storage`、`browser_load_storage` |
| iframe、下载与弹窗 | `browser_frame`、`browser_downloads`、`browser_wait_download`、`browser_dialog` |
| 图片文字识别 | `browser_ocr`、`browser_image_text` |

通用约定：

- 失败以 `isError: true` 的工具结果返回，错误信息在 `content`；参数不合法按协议错误返回，服务不中断。
- `browser_navigate` 可传 `readyText` 等关键文字，`readyTextFound: false` 表示等待超时；慢页面传 `timeoutMs`，超时后停止加载并返回 `timedOut: true`。
- `browser_eval` 与 `browser_text` 结果默认截断到 20000 字符，`maxChars: 0` 关闭。
- `browser_console` 读取控制台输出、未捕获异常、资源加载失败与 4xx/5xx，最多保留 200 条；`limit` 控制返回条数。
- `browser_image_text` 用本机 tesseract 识别图片文字，默认 `chi_sim+eng`，不需要浏览器实例；需安装 `tesseract-ocr` 与中文语言包，可用 `TESSERACT_BIN` 覆盖路径。

### 截图标注

`browser_screenshot_marked` 截图时在目标元素上画红框并在框旁写文字，适合多端数值对比与问题定位取证。标注层截图后自动移除，不改页面。

```json
{
  "path": "/tmp/compare.png",
  "crop": "marks",
  "margin": 24,
  "marks": [
    { "selector": "tbody tr:nth-child(1)", "label": "示例行：数值 A", "pad": 6 },
    { "text": "示例区域", "label": "示例区域：18 ÷ 20 = 90%", "color": "#ff0000" },
    { "rect": { "x": 300, "y": 400, "w": 500, "h": 200 }, "label": "图表区域" },
    { "text": "13800000000", "label": "手机号", "mask": true }
  ],
  "fullPage": false
}
```

- `selector`、`text`、`rect` 三选一；`text` 按可见文字找最内层元素，`rect` 用文档坐标。
- 自动加 ①②③ 编号，返回 `legend` 可直接写进报告；`numbered: false` 关闭。
- `label` 为框旁文字，`color` 默认 `#ff0000`，`pad` 默认 4。
- `mask: true` 黑底加模糊，用于手机号、身份证等脱敏。
- `crop: "marks"` 只截标记区域，`margin` 控制四周留白。
- 默认输出 png；传 `format: "jpeg"` 才用 `quality`。

### iframe 与 Shadow DOM

- `browser_frame` 列出、进入、退出 frame：`list` 显示 `kind: "same"`（同源）与 `kind: "oopif"`（跨站）；`attach` 传 `frameId`，`main` 回主页面，导航会自动回主页面。
- 同源 frame 走执行上下文，跨站 frame 走独立会话。进入后 JS 类工具跟随该 frame；坐标点击与截图仍按主页面，`browser_screenshot_marked` 只能用于主页面。
- `browser_click`、`browser_type`、`browser_text`、`browser_wait_for`、`browser_screenshot_element` 支持 `deep: true`，递归穿透 `shadowRoot`。

### 下载、弹窗与控制台

- 下载：文件落到实例自己的目录；`browser_wait_download` 等完成并返回绝对路径，`browser_downloads` 查看列表；等待下载不占实例队列。
- 弹窗：`alert`、`confirm`、`prompt`、`beforeunload` 默认自动接受并记录历史；`browser_dialog` 切换接受或拒绝、填写 prompt 文本、查看与清空历史。
- 控制台：`browser_console` 汇总页面输出、未捕获异常、资源加载失败与 4xx/5xx，操作失败先看这里。

### 登录态

- 表单登录后用 `browser_save_storage` 保存 Cookie、localStorage、sessionStorage；下次 `browser_load_storage` 或 `browser_launch({ storage })` 恢复。
- `browser_close({ instanceId, saveStorage })` 可在关闭前保存。
- 存储操作只作用于所传实例；只给 token 常缺角色与菜单，键值以前端实际存储为准。

### 站点 CLI 与技能

通用操作留在 MCP；单个站点有专属数据结构和风控时，用站点描述符 + 技能说明，避免把站点细节堆进 MCP。站点通过 `cli/sites/index.mjs` 注册；新增站点只加适配器文件与一条注册项，`cli/site.mjs` 与驱动不用改。

| 站点 | CLI | 技能 |
|---|---|---|
| 淘宝/天猫 | `cli/site.mjs taobao`：`status`、`search`、`item`；读页面内嵌 SKU 与 `skuId` 准价 | `skills/taobao-shopping` |

CLI 连接正在运行的 MCP 浏览器调试端口（默认 `BROWSER_PORT` 或 9444），不自己启动浏览器。需要 Node 22+ 的内置 WebSocket。人机验证由用户在可见窗口完成，CLI 遇到验证以退出码 3 停止。

### 其他约定

- 等待：`browser_wait_for` 支持文字出现/消失与元素 `attached`/`detached`/`visible`/`hidden`；`browser_wait_for_response` 按 URL 子串与状态码等响应，调用前已到达的响应也能命中。
- 交互：`browser_click` 返回候选数与命中元素摘要，支持 `index`、`switchNewTab`、`expectText`、`expectSelector`；`browser_type` 支持 `contenteditable` 并返回实际文本。
- 新页签：`target="_blank"` 链接自动改用真实鼠标点击；`browser_new_page` 主动新建标签页并切换；`browser_target` 支持 `close`、`closeOthers` 与按 `latest`/`urlContains` 切换。
- 辅助：`browser_find` 列候选元素，`browser_ocr` 截元素并识别，`browser_info` 查环境。
