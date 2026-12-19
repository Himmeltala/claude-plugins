# 远程命令证据截图

把远端执行过的命令与返回发给别人（缺陷评论、测试记录、分析文档）时，按本规范。

## 规则

1. **一条命令一张图**。多条命令分别生成、分别截图，不拼在一张图里。
2. **只放真输入与真返回**。`command`、`stdout`、`stderr` 必须来自 `remote_exec` 等工具的实际结果，不补写、不改写、不伪造。
3. **不遮内容**。生成器按原样渲染；密码、令牌等敏感值也会显示，截图外发前由调用方自己确认。
4. **不要窗口标题栏**。页面只有终端面板：提示符、命令回显、输出。
5. **不加说明文字**。图里不写标题、问题描述、结论，说明放评论或文档正文。
6. ANSI 控制序列默认去掉，避免截图出现乱码；需要保留原序列时传 `"stripAnsi": false`。
7. 输出过长按行分段，每段一张图，不截断内容。

## 流程

1. 用 `remote_exec` 执行命令，记录 `command`、`stdout`、`stderr`。
2. 用 `${CLAUDE_PLUGIN_ROOT}/cli/command_shot.py render` 生成 HTML（JSON 规格见下）。
3. 用浏览器插件打开 `file://...html`。
4. 整页截图保存 PNG。
5. 上传或嵌入时每张图单独引用。

## 规格

| 字段 | 说明 |
|---|---|
| `command` | 执行的命令原文，必填 |
| `stdout` | 标准输出，可选 |
| `stderr` | 标准错误，可选；接在标准输出之后 |
| `prompt` | 提示符，默认 `root@linux:~#` |
| `theme` | `dark` 或 `light`，默认 `dark` |
| `stripAnsi` | 是否去掉 ANSI 控制序列，默认 `true` |
| `out` | HTML 输出路径，必填 |

Windows 与 PowerShell 用 `prompt` 覆盖，例如 `C:\Users\Administrator>`、`PS C:\Users\Administrator>`。

## 示例

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/cli/command_shot.py render --json '{
  "command": "df -h",
  "stdout": "Filesystem      Size  Used Avail Use% Mounted on\n/dev/sda1        40G   12G   26G  32% /\n",
  "prompt": "root@linux:~#",
  "out": "/tmp/df.html"
}'
```

样式模板见 `${CLAUDE_PLUGIN_ROOT}/cli/command_shot_template.html`，可直接改成其他字段。
