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

## 登录态

- 表单登录：`browser_type` 填账号密码，点登录
- 登录后立刻 `browser_save_storage` 存 `Cookies + localStorage + sessionStorage`；下次启动用 `browser_load_storage` 恢复，避免重新登录和验证码；两者只作用于所传实例
- 单点/Cookie：先在站点内取 token，再用 `browser_set_storage` 写 localStorage/sessionStorage
- 写入的键值以前端实际存储为准；只写 token 常会缺角色/菜单，需要一起写

更多页面套路见 `references/browser-recipes.md`。
