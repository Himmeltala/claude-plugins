---
name: headless-browser
description: 通用浏览器操作（无头或有头）：启动 Chromium、导航、点击、输入、选择下拉、翻页、等待、截图、滚动、上传文件、写入浏览器存储。适用于任意 Web 页面与组件库。
---

# 浏览器操作

MCP 服务名 `chromium`，工具全名是 `mcp__plugin_browser_chromium__<工具名>`，下文用服务器原始工具名（如 `browser_launch`）。一个 MCP 服务共用一个 Chromium 进程；`browser_launch` 新建隔离实例并返回 `instanceId`，后续调用带上它。工具失败看 `isError` 与 `content`，不要只看业务字段。

## 基本流程

1. `browser_launch`：新建实例，默认 1440×900、无头；传 `headless: false` 启动有头，需要 `DISPLAY` 或 `WAYLAND_DISPLAY`。可传 `storage` 载入登录态。
2. `browser_navigate`：可传 `readyText` 等关键文字，`readyTextFound: false` 表示等待超时；慢页面传 `timeoutMs`，超时停止加载并返回 `timedOut: true`。
3. 操作：`browser_click`、`browser_type`、`browser_select`、`browser_next_page`。元素未找到时 `ok: false`、`found: false`。
4. 等结果：`browser_wait_for`，再 `browser_screenshot`。
5. 结束：`browser_close` 传自己的 `instanceId`；全部结束传 `all: true`，会结束 Chromium 进程。

## 实例与并发

- 每个代理各管一个实例，登录态互不共享，适合不同账号并行测试。
- `browser_launch`、`browser_close`、`browser_image_text`、`browser_info` 在实例之外调用；其余工具可传 `instanceId`，唯一实例时可省略，多个实例必须传。
- 登录态各自 `browser_load_storage`，互不覆盖。
- 不同实例并行执行，同一实例内串行，不要在同一实例上并发操作。
- 关闭实例会立刻中止该实例未完成的调用，其他实例不受影响。
- 有头与无头是进程级参数，同一进程内不能混用；切换模式先 `browser_close({ all: true })` 再重新 launch。

## 定位

- 优先稳定 `selector`（id、name、data-*、语义 class），其次按可见文字 `text`；工具归一化空白，兼容「新 增」这类按钮。
- 下拉用 `browser_select`，给字段标签与选项文字，原生与自定义下拉都支持。
- 翻页用 `browser_next_page`，按 aria-label、title、文字与常见分页类名查找。
- `browser_find` 按选择器返回候选摘要，支持 `deep`。
- `browser_text` 超过 `maxChars`（默认 20000）时截断并标注总字符数。
- `browser_eval` 大结果默认截断到 20000 字符，完整内容传 `maxChars: 0`；组件不响应模拟点击时，用它调页面实例或派发原生事件。

## 操作

- 点击：`browser_click` 返回 `matches`（候选数）与 `matched`（标签、文本、href、class）；多候选用 `index`。按文字查找时优先最内层最小可见元素。可传 `expectText`、`expectSelector` 等结果，超时返回 `expectFound: false`。
- 输入：`browser_type` 支持 `input`、`textarea` 与 `contenteditable`，返回实际文本；`clear` 默认替换原内容，也支持 `expectText`、`expectSelector`。
- 悬停：`browser_hover` 支持 selector、可见文字或坐标；iframe 内退化为派发鼠标事件，CSS `:hover` 菜单可能不生效。
- 键盘：`browser_key` 发单键或组合键（`Enter`、`Escape`、`Tab`、`ArrowDown`、`Ctrl+A`、`Shift+Tab` 等）；可先给 `selector` 聚焦，`text` 覆盖可打印键写入的文字。
- cookie：`browser_cookie` 的 `list` 可按 `name`、`domain` 过滤；`set` 需 `name`、`value`，`domain` 不传时从 `url` 取；`delete` 按 `name`；`clear` 清空本实例。只给 cookie 登录直接 `set`。
- 存储：`browser_set_storage` 写 localStorage/sessionStorage；键值以前端实际存储为准，只写 token 常缺角色与菜单。

## 等待

`browser_wait_for` 支持 `text`（等出现）、`textGone`（等消失）、`selector`（等存在）与 `selector + state`。`state` 取 `attached`、`detached`、`visible`、`hidden`；`hidden` 含元素不存在。等 loading、按钮可点、遮罩关闭都用它，不要固定 `sleep`。

`browser_wait_for_response` 按 `urlContains`、`status` 等响应，调用前已到达的也能命中；超时错误带最近响应，4xx/5xx 会自动写进 `browser_console`（`type: "http"`）。

## 截图

- `browser_screenshot` 传绝对路径，自动建目录；命名 `编号-步骤-说明`。异步页面先等文本或选择器，再等 1~2 秒。
- 标重点优先用 `browser_screenshot_marked`，不要手写 HTML：`marks` 传 `selector`、`text` 或 `rect`，自动编号 ①②③、画红框与文字；`mask` 脱敏，`crop: "marks"` 只截标记区域，默认 png。
- `browser_screenshot_element` 只截指定元素，自动滚入视野，仅主页面；小元素可传 `scale` 放大。
- `browser_save_image` 按 `img`/`canvas` 原图尺寸保存；跨域图片可能读取失败，改用元素截图加 `scale`。
- `browser_pdf` 整页导出 PDF，支持 `landscape`、`printBackground`、`format`。
- `browser_image_text` 用本机 tesseract 识别本地图片，默认 `chi_sim+eng`，只出文字；页面有文字时优先 `browser_text` 或 `browser_eval`。

## 页签与弹窗

- `target="_blank"` 链接自动改用真实鼠标点击，避免被弹窗拦截；也可传 `trusted: true`。真实点击只支持主页面，活动 frame 是 iframe 时先 `browser_frame main`。
- `browser_new_page` 主动开页签，默认切过去；`switch: false` 只建不切。
- `browser_target` 支持 `list`、`close`、`closeOthers`、`attach`（`latest`、`urlContains` 或 `targetId`）；关闭当前页签自动切到剩余页签，没有时提示先 `browser_new_page`。
- 弹窗：`alert`、`confirm`、`prompt`、`beforeunload` 默认自动接受并记入历史。`browser_dialog` 的 `accept`/`dismiss` 切换策略，`promptText` 填内容，`list` 看历史，`clear` 清空。

## iframe 与 Shadow DOM

- `browser_frame` 的 `list` 列出全部 frame：`kind: "same"` 同源，`kind: "oopif"` 跨站；`attach` 传 `frameId` 进入，`main` 回主页面，导航会自动回主页面。
- 进入 frame 后，`browser_text`、`browser_click` 的 selector/文字、`browser_type`、`browser_select`、`browser_wait_for`、`browser_eval`、`browser_scroll` 作用于该 frame。
- 坐标点击与整页截图仍按主页面；`browser_screenshot_marked` 只能用于主页面。跨站 iframe 内优先 selector 或文字定位。
- 组件库常把内容放在 Shadow DOM。给 `browser_click`、`browser_type`、`browser_text`、`browser_wait_for`、`browser_screenshot_element` 传 `deep: true`，递归穿透 `shadowRoot`。
- `browser_ocr` 截元素并 OCR，支持 `deep`、`lang`、`psm`。

## 下载与控制台

- 下载：点击后 `browser_wait_download` 等完成并拿绝对路径，可传 `filename` 精确匹配，默认 30 秒；`browser_downloads` 查看列表，`action: "clear"` 清空；等待不阻塞同实例其他工具。
- 控制台：`browser_console` 读输出、未捕获异常、资源加载失败与 4xx/5xx，最多保留 200 条；`limit` 控制条数，`clear` 清空。操作失败先看这里。

## 登录态复用

- 表单登录后用 `browser_save_storage` 存 Cookies、localStorage、sessionStorage；下次 `browser_load_storage` 或 `browser_launch({ storage })` 恢复，避免重登与验证码。
- 关闭时可用 `browser_close({ instanceId, saveStorage })` 保存。存储操作只作用于所传实例。
- `browser_info` 查看插件版本、Chromium 与 tesseract 路径、端口、实例摘要。

## 环境变量

- `CHROMIUM_BIN`：浏览器路径；未设置时依次查找 `/usr/bin/chromium`、`/usr/bin/chromium-browser`、`/usr/bin/google-chrome-stable`、`/usr/bin/google-chrome`、`/opt/google/chrome/chrome`。
- `BROWSER_PROFILE`：profile 根目录，默认 `/tmp/claude-browser-profile`；实际按端口隔离为 `<BROWSER_PROFILE>-<端口>`。
- `BROWSER_PORT`：调试端口起始值，默认 9444，被占用时自动顺延。
- `TESSERACT_BIN`：tesseract 路径，默认 `/usr/bin/tesseract`。

更多页面套路见 `references/browser-recipes.md`。
