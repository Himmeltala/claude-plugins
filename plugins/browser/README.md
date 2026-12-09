# browser

通用无头浏览器插件：Chromium MCP 与操作配方，不绑定具体系统或前端框架。

## 组件

| 组件 | 类型 | 作用 |
|---|---|---|
| `headless-browser` | 技能 | 导航、定位、截图、iframe、下载、弹窗、控制台、登录态与页面套路 |
| `chromium` | MCP | 导航、点击、输入、下拉、翻页、等待、截图、上传、存储、iframe、下载、弹窗、控制台与图片文字识别 |

## 安装

```bash
claude plugin install browser@himmeltala-claude-plugins
```

项目级安装（`-s project`）与更新方式见仓库根目录的 `README.md`。

## 使用

浏览器默认 `/usr/bin/chromium`，可用 `CHROMIUM_BIN`、`BROWSER_PROFILE`、`BROWSER_PORT` 覆盖。`BROWSER_PORT`（默认 9444）是起始端口，被占用时自动顺延；profile 按端口隔离为 `<BROWSER_PROFILE>-<端口>`，多会话可并行。

一个 MCP 服务共用一个 Chromium 进程。`browser_launch` 新建隔离实例并返回 `instanceId`，不同实例的 cookie、localStorage、sessionStorage 互不可见，适合同一会话内多账号并行测试；不同实例并行执行，同一实例内串行。`port` 只在创建进程时生效，进程已存在时忽略。

`browser_launch`、`browser_image_text`、`browser_info` 不按实例寻址；其余工具可传 `instanceId`，唯一实例时可省略，多个实例必须传。`browser_close` 传 `instanceId` 只关该实例，`all: true` 关闭全部并结束 Chromium 进程；关闭实例会立即中止其未完成的调用。

## 工具

`browser_launch`、`browser_navigate`、`browser_new_page`、`browser_click`、`browser_hover`、`browser_key`、`browser_type`、`browser_select`、`browser_next_page`、`browser_wait_for`、`browser_text`、`browser_eval`、`browser_find`、`browser_screenshot`、`browser_screenshot_element`、`browser_screenshot_marked`、`browser_save_image`、`browser_ocr`、`browser_pdf`、`browser_scroll`、`browser_upload`、`browser_set_storage`、`browser_save_storage`、`browser_load_storage`、`browser_cookie`、`browser_target`、`browser_frame`、`browser_downloads`、`browser_wait_download`、`browser_wait_for_response`、`browser_dialog`、`browser_console`、`browser_image_text`、`browser_info`、`browser_close`

- 失败以 `isError: true` 的工具结果返回，错误信息在 `content`；参数不合法按协议错误返回，服务不中断。
- `browser_image_text` 用本机 tesseract 识别图片文字，默认 `chi_sim+eng`，不需要浏览器实例；需安装 `tesseract-ocr` 与中文语言包，可用 `TESSERACT_BIN` 覆盖路径。
- `browser_navigate` 支持 `timeoutMs`，慢页面超时后停止加载并返回 `timedOut: true`；`browser_eval` 与 `browser_text` 结果默认截断到 20000 字符，`maxChars: 0` 关闭。

其他能力：

- iframe：`browser_frame` 列出、进入、退出 frame；同源走执行上下文，跨站走独立会话。进入后 JS 类工具跟随该 frame，坐标点击与截图仍按主页面。
- 下载：文件落到实例自己的目录；`browser_wait_download` 等完成并返回绝对路径，`browser_downloads` 查看列表；等待下载不占实例队列。
- 弹窗：默认自动接受并记录历史；`browser_dialog` 切换接受或拒绝、填写 prompt 文本、查看与清空历史。
- 控制台：`browser_console` 读取控制台输出、未捕获异常、资源加载失败与 4xx/5xx，最多保留 200 条。
- 等待：`browser_wait_for` 支持文字消失与元素 `attached`/`detached`/`visible`/`hidden` 状态；`browser_wait_for_response` 按 URL 子串与状态码等响应，调用前已到达的响应也能命中。
- 交互：`browser_click` 返回候选数与命中元素摘要，支持 `index`、`switchNewTab`、`expectText`、`expectSelector`；`browser_type` 支持 `contenteditable` 并返回实际文本；`browser_select` 选下拉，`browser_next_page` 点下一页；`browser_hover`、`browser_key`、`browser_scroll`、`browser_upload` 分别处理悬停、按键、滚动与文件上传。
- Shadow DOM：`browser_click`、`browser_type`、`browser_text`、`browser_wait_for`、`browser_screenshot_element` 支持 `deep: true`，递归穿透 `shadowRoot`。
- 新页签：`target="_blank"` 链接自动改用真实鼠标点击；`browser_new_page` 主动新建标签页并切换；`browser_target` 支持 `close`、`closeOthers` 与按 `latest`/`urlContains` 切换。
- 登录态：`browser_save_storage`/`browser_load_storage` 与 `browser_launch({ storage })`、`browser_close({ saveStorage })` 保存恢复 Cookie、localStorage、sessionStorage。
- 辅助：`browser_find` 列候选元素，`browser_ocr` 截元素并识别，`browser_info` 查环境。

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
