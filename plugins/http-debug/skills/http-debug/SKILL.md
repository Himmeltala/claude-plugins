---
name: http-debug
description: 用 curl 调用 HTTP 接口并把请求、响应、状态码、耗时生成证据截图。用户在调试接口、验证转发、复现接口问题时使用。目标在远端时配合 remote-access 执行，截图借助浏览器插件。
---

# 接口调试

调用接口用 curl，证据截图用本插件 `cli/http_shot.py`。目标在远端时，先通过 `remote-access` 的 `remote_exec` 执行 curl，再拿结果生成 Postman 风格的截图页。

## 调用方式

技能目录上两级是插件根，脚本在 `<插件根>/cli/http_shot.py`。

```bash
python3 -I <插件根>/cli/http_shot.py list
python3 -I <插件根>/cli/http_shot.py schema render
python3 -I <插件根>/cli/http_shot.py render --json '<JSON>'
```

参数用 `--json '<JSON>'`、`--args-file <文件>`，或不传时从 stdin 读。成功写 JSON 到 stdout（`{"ok": true, "out": "...html"}`），退出码 0 成功、2 参数错误、1 生成失败。

## 执行位置

- **本地**：直接执行 `curl`。
- **远端**：用 `remote-access` 的 `remote_exec` 执行 `curl.exe`（Windows）或 `curl`（Linux）。Windows 走 `cmd`，不要在 PowerShell 里拼引号，反斜杠转义会被原样传入导致请求体不是合法 JSON。
- 需要断言退出码与响应体时，curl 加 `-w '\nHTTP %{http_code} TIME %{time_total}\n'`，一次拿到状态码与耗时。
- 远端能力不可用时，提示用户目标不可达，不要伪造结果。

## curl 约定

```bash
curl -s -m 30 -X POST 'http://127.0.0.1:18080/cameras/previewURLs' \
  -H 'Content-Type: application/json' \
  -d '{"cameraIndexCode":"..."}' \
  -w '\nHTTP %{http_code} TIME %{time_total}\n'
```

- 一律带 `-m` 超时，避免挂死。
- `Authorization`、`Cookie`、`token`、`secret` 一类请求头在截图前打码，只留前缀。
- 响应体过大（超过 20000 字符）截断并注明截断位置，不把整包塞进图。
- 二进制响应（图片、流）不生成截图页，改说明类型与大小。

## 证据截图

规则：一次请求一张图，图上只有请求与响应，不写说明文字；需要强调就画红框（`mark`），不是往页面里写字。

1. 用 `http_shot.py render` 生成 HTML。
2. 用浏览器插件打开 `file://...html`。
3. 整页截图保存 PNG；`mark` 已在页内画出红框，不需要额外标注。
4. 上传或嵌入时每张图单独引用。

## 截图规格

| 字段 | 说明 |
|---|---|
| `url` | 请求地址，必填 |
| `method` | HTTP 方法，默认 GET |
| `title` | 顶部标签，默认 `METHOD URL` |
| `requestHeaders` | 请求头对象 |
| `requestBody` | 请求体字符串，JSON 会格式化 |
| `status` | 响应状态码，决定颜色：2xx 绿、3xx 黄、4xx/5xx 红 |
| `statusText` | 状态说明，如 `OK` |
| `elapsedMs` | 耗时毫秒 |
| `responseHeaders` | 响应头对象 |
| `responseBody` | 响应体字符串，JSON 会格式化 |
| `mark` | 红框目标：`request`、`response`、`status` |
| `theme` | `dark` 或 `light`，默认 `dark` |
| `out` | HTML 输出路径，必填 |

示例：

```bash
python3 -I <插件根>/cli/http_shot.py render --json '{
  "url": "http://127.0.0.1:18080/cameras/previewURLs",
  "method": "POST",
  "requestHeaders": {"Content-Type": "application/json"},
  "requestBody": "{\"cameraIndexCode\":\"6b667cca...\"}",
  "status": 200,
  "statusText": "OK",
  "elapsedMs": 83,
  "responseHeaders": {"Content-Type": "application/json"},
  "responseBody": "{\"code\":\"0\",\"msg\":\"success\",\"data\":{\"url\":\"rtsp://...\"}}",
  "mark": "response",
  "out": "/tmp/api-preview.html"
}'
```

样式模板见 `<插件根>/cli/http_shot_template.html`，可直接改成其他字段。

## 输出约定

- 截图 HTML 放临时目录或用户指定目录，不写进代码仓库。
- 多接口对比时不拼图，逐张截图，说明写在评论或文档正文。
- 失败态（超时、连接拒绝、证书错误）同样可以截图，`status` 留空，在响应体里写 curl 报错原文。
