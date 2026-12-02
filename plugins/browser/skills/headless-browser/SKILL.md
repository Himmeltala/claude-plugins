---
name: headless-browser
description: 通用无头浏览器操作：启动 Chromium、导航、点击、输入、选择下拉、翻页、等待、截图、滚动、上传文件、写入浏览器存储。适用于任意 Web 页面与组件库。
---

# 无头浏览器操作

MCP 服务名 `chromium`，工具前缀 `browser_`。一个 MCP 服务共用一个 Chromium 进程，每次 launch 新建一个隔离实例，返回 `instanceId`；后续调用带上它操作对应实例。

## 基本流程

1. `browser_launch`：新建实例并返回 `instanceId`，默认 1440×900；同一进程可开多个实例，各实例的 cookie 与本地存储互不可见
2. `browser_navigate`：传 URL，可给 `readyText` 等关键文字出现；返回 `readyTextFound`，为 `false` 表示等待超时、页面可能未就绪；慢页面给 `timeoutMs`，超时后自动停止加载并返回 `timedOut: true`
3. 操作：`browser_click` / `browser_type` / `browser_select` / `browser_next_page`；结果带 `ok`，元素未找到时 `ok: false`、`found: false`，原有 `result` 取值保留
4. 等结果：`browser_wait_for`（文本或选择器）再 `browser_screenshot`
5. 结束：`browser_close`，传自己的 `instanceId`；全部结束时传 `all: true`

## 并发测试（同一会话多代理）

每个代理各管一个实例，登录态完全不共享，适合国家级、省级等不同账号并行测试。

1. 每个代理先 `browser_launch`，记下返回的 `instanceId`（`b1`、`b2`…）
2. 之后每次工具调用都传自己的 `instanceId`；只有唯一实例时才可省略
3. 不同账号各自 `browser_load_storage` 载入登录态，互不覆盖
4. 不同实例的调用并行执行；同一实例内仍按调用顺序串行，不要在同一实例上并发操作
5. 代理结束 `browser_close` 传自己的 `instanceId`；全部结束用 `all: true`，后者会结束 Chromium 进程
6. 关闭实例会立即中止该实例未完成的等待，其他实例不受影响

## 等待条件

- `browser_wait_for` 支持 `text`（等出现）、`textGone`（等消失）、`selector`（等存在）以及 `selector + state`。
- `state` 取 `attached`、`detached`、`visible`、`hidden`；`hidden` 包含元素不存在。
- 等 loading 消失、等按钮可点、等遮罩关闭，优先用它，不要靠固定 `sleep`。

## 悬停与键盘

- `browser_hover` 支持 selector、可见文字或坐标；iframe 内退化为派发鼠标事件，CSS `:hover` 菜单可能不生效。
- `browser_key` 发单键或组合键：`Enter`、`Escape`、`Tab`、`ArrowDown`、`Ctrl+A`、`Shift+Tab` 等；可先传 `selector` 聚焦，`text` 覆盖可打印键写入的文字。

## cookie

- `browser_cookie` 的 `list` 可按 `name`、`domain` 过滤；`set` 需要 `name`、`value`，`domain` 不传时从 `url` 取；`delete` 按 `name`；`clear` 清空本实例上下文。
- 只给 cookie 的登录直接 `set`；断言会话时用 `list`。

## 元素截图与 PDF

- `browser_screenshot_element` 只截指定元素，自动滚入视野；只支持主页面。小元素可传 `scale` 放大输出。
- `browser_save_image` 按 `img` 或 `canvas` 的原图尺寸保存，适合二维码、验证码、图表；跨域图片可能读取失败，改用元素截图加 `scale`。
- `browser_pdf` 把整页打印为 PDF，支持 `landscape`、`printBackground`、`format`。

## 接口响应

- `browser_wait_for_response` 按 `urlContains` 与 `status` 等响应，调用前已到达的也能命中；超时错误里带最近响应。
- 4xx/5xx 会自动写进 `browser_console`，`type` 为 `http`。

## Shadow DOM

- 现代组件库常把内容放在 Shadow DOM，普通选择器打不到。给 `browser_click`、`browser_type`、`browser_text`、`browser_wait_for`、`browser_screenshot_element` 传 `deep: true`，会递归穿透 `shadowRoot` 查找。
- B 站评论区这类嵌套 Shadow DOM：先 `deep` 定位 `bili-comments` 内的元素，再操作。

## 新页签

- 带 `target="_blank"` 的链接，`browser_click` 会自动改用真实鼠标点击，避免 JS 点击被弹窗拦截；也可以显式传 `trusted: true`。
- 需要主动开页签用 `browser_new_page`，传 `url` 并默认切换过去；`switch: false` 只建不切。
- 真实点击只支持主页面，活动 frame 是 iframe 时先 `browser_frame main`。

## 点击与操作验证

- `browser_click` 返回 `matches`（候选数）与 `matched`（标签、文本、href、class），点错元素能立刻发现；多个候选用 `index` 选。按文字查找时优先最内层最小可见元素，减少命中大容器。
- 操作后要等结果，传 `expectText` 或 `expectSelector`，超时返回 `expectFound: false`，不必再单独 eval。
- `target="_blank"` 链接自动真实点击；加 `switchNewTab: true` 直接切到新页签。
- `browser_type` 同样支持 `expectText`、`expectSelector`；`input`、`textarea` 与 `contenteditable` 都能写，返回实际文本。

## 页签管理

- `browser_target` 支持 `close`、`closeOthers`、`attach { latest: true }`、`attach { urlContains }`。
- 关闭当前页签会自动切到剩余页签；没有剩余页面时提示先 `browser_new_page`。

## 登录态复用

- `browser_launch({ storage })` 启动后直接载入登录态。
- `browser_close({ instanceId, saveStorage })` 关闭前保存登录态。
- `browser_info` 查看插件版本、Chromium 与 tesseract 路径、端口、实例摘要。

## 查找与元素 OCR

- `browser_find` 按选择器返回候选元素摘要，支持 `deep`。
- `browser_ocr` 截取元素并 OCR，一次拿到文本，支持 `deep`、`lang`、`psm`。
- `browser_text` 超过 `maxChars`（默认 20000）时截断并标注总字符数。

## 定位策略

- 优先稳定 `selector`（id、name、data-*、语义 class）
- 其次按可见文字 `text`；工具会归一化空白，兼容“新 增”这类按钮
- 下拉用 `browser_select`：给字段标签和选项文字，原生 select 与自定义下拉都支持
- 翻页用 `browser_next_page`：按 aria-label、title、文字和常见分页类名查找
- 组件事件不响应模拟点击时，用 `browser_eval` 调页面实例或派发原生事件；大结果默认截断到 20000 字符，需要完整内容传 `maxChars: 0`
- 页面新开标签后，用 `browser_target` 的 `list` 列出本实例的标签、`attach` 传 `targetId` 切换操作目标

## 截图

- `browser_screenshot` 传绝对路径，自动建目录
- 命名 `编号-步骤-说明`
- 异步页面先等文本/选择器，再等 1~2 秒截图
- 需要标重点时优先用 `browser_screenshot_marked`，不要手写 HTML 再截：`marks` 传 `selector`、`text` 或 `rect`，自动编号 ①②③、画红框和文字；`mask` 脱敏，`crop: "marks"` 只截标记区域，默认 png
- 截图后要知道图里的文字，用 `browser_image_text` 传本地图片路径，走本机 tesseract，无需浏览器实例；默认 `chi_sim+eng`，只出文字，不描述布局、颜色与图形。页面本身有文字时优先用 `browser_text` 或 `browser_eval`，更准更快

## iframe

后台页面常把功能放在 iframe 里，主文档里点不到。

- `browser_frame` 的 `list` 列出本实例文档内全部 frame：`kind: "same"` 是同源，`kind: "oopif"` 是跨站。
- `attach` 传 `frameId` 进入；之后 `browser_text`、`browser_click` 的 selector/文字、`browser_type`、`browser_select`、`browser_wait_for`、`browser_eval`、`browser_scroll` 都作用于该 frame。
- `main` 回主页面；导航会自动回主页面。
- 坐标点击、整页截图仍按主页面；`browser_screenshot_marked` 只能在主页面用，活动 frame 是 iframe 时会报错。
- 跨站 iframe 内优先用 selector 或文字定位，不用坐标。

## 下载

- 点击下载后，用 `browser_wait_download` 等完成并拿绝对路径；可传 `filename` 精确匹配，默认等 30 秒。
- `browser_downloads` 查看当前实例全部下载与状态；`action: "clear"` 清空列表。
- 等待下载不阻塞同实例其他工具。

## 弹窗

- `alert`、`confirm`、`prompt`、`beforeunload` 默认自动接受，避免页面卡死，并记入历史。
- `browser_dialog` 的 `accept` / `dismiss` 切换策略；`promptText` 填 prompt 内容；`list` 查看历史与当前策略；`clear` 清空历史。

## 控制台与页面错误

- `browser_console` 读取控制台输出、未捕获异常、日志与资源加载失败，最多保留 200 条；`limit` 控制返回条数，`clear` 清空。
- 页面操作失败时先看这里，比截图更快定位问题。

## 登录态

- 表单登录：`browser_type` 填账号密码，点登录
- 登录后立刻 `browser_save_storage` 存 `Cookies + localStorage + sessionStorage`；下次启动用 `browser_load_storage` 恢复，避免重新登录和验证码；两者只作用于所传实例
- 单点/Cookie：先在站点内取 token，再用 `browser_set_storage` 写 localStorage/sessionStorage
- 写入的键值以前端实际存储为准；只写 token 常会缺角色/菜单，需要一起写

更多页面套路见 `references/browser-recipes.md`。
