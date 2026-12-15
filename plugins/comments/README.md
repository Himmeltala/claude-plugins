# comments

团队注释规范插件：注释怎么留、怎么清。

## 组件

| 组件 | 类型 | 作用 |
|---|---|---|
| `comment-trim` | 技能 | 代码内部注释的通用写法与裁剪；语言专属注释规则放在 `skills/comment-trim/references/` |
| `header-comment` | 技能 | 文件头的通用六字段规则与批量 CLI；语言专属写法放在 `skills/header-comment/references/`，具体语言由 `cli/header_comment_tool/languages/` 处理器执行 |

## 安装

```bash
claude plugin install comments@himmeltala-claude-plugins
```

项目级安装（`-s project`）与更新方式见仓库根目录的 `README.md`。

## 使用

- 说"注释太乱帮我清一下"：走 `comment-trim` 的裁剪规则
- 说"把 xxx 模块的注释批量清掉"：走 `comment-trim` 的存量清理流程
- `/comments:comment-trim`：显式走一遍规则
- 说"文件头怎么写"、"类头 Javadoc 怎么写"、"@Author 写谁"：触发 `header-comment`

注释的篇幅、符号约束与格式以本插件规则为准。
