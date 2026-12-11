# http-debug

接口调试与证据截图：用 curl 调用 HTTP 接口，把请求、响应、状态码、耗时生成 Postman 风格截图页。目标在远端时借助 `remote-access` 执行，截图借助 `browser` 插件。

## 组件

| 组件 | 类型 | 作用 |
|---|---|---|
| `http-debug` | 技能 | curl 约定、执行位置、截图规则与规格 |
| `cli/http_shot.py` | 命令 | 按 JSON 规格生成请求/响应对照 HTML |
| `cli/http_shot_template.html` | 模板 | 截图页样式样例，可直接改 |

## 依赖

- 插件间是技能层调用约定，不是代码依赖：
  - 目标在远端 → `remote-access` 的 `remote_exec` 执行 curl
  - 截图 → `browser` 插件打开 `file://` 并截整页
- 缺任一依赖时降级：本地执行、或提示用户手动截图。

## 安装

```bash
claude plugin install http-debug@himmeltala-claude-plugins
```

## 使用

```bash
python3 cli/http_shot.py list
python3 cli/http_shot.py schema render
python3 cli/http_shot.py render --json '{"url":"http://127.0.0.1:18080/cameras/previewURLs","method":"POST","requestBody":"{\"cameraIndexCode\":\"...\"}","status":200,"statusText":"OK","elapsedMs":83,"responseBody":"{\"code\":\"0\"}","mark":"response","out":"/tmp/api.html"}'
```

参数来源优先级：`--args-file` > `--json` > stdin。成功输出 `{"ok": true, "out": "...html"}`；`--pretty` 格式化输出。退出码 0 成功、2 参数错误、1 生成失败，错误写 stderr。

## 行为

- `status` 决定状态码颜色：2xx 绿、3xx 黄、4xx/5xx 红；不传 `status` 时不显示状态块。
- Postman 风格布局：顶部页签、方法徽章与 URL 栏、请求与响应分区、Headers 表格。
- `requestBody`、`responseBody` 是 JSON 时自动缩进并高亮（键、字符串、数字、字面量），其余原样输出；HTML 特殊字符转义。
- `mark` 可选，只接受 `request`、`response`、`status`；默认不画红框，需要强调时才传。
- `theme` 支持 `dark`、`light`，默认 `dark`。
- 生成器只产出 HTML，不负责截图，也不访问网络。
