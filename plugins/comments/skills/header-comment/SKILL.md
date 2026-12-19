---
name: header-comment
description: 新建或修改源文件，需要补齐或更新文件头注释时使用。按语言规范处理文件头：多数语言共用六字段文件头，部分语言不写文件头或使用专属文档注释；注释符号、位置与写法见 references。触发词：文件头注释、头文件注释、补个文件头、加文件头、@Author 写谁、@Date、@LastEditors、@LastEditTime、@FilePath、@Description、文件头怎么写、新建文件要加头吗。
argument-hint: "[要处理的文件或目录]"
allowed-tools: [Read, Edit, Write, Grep, Glob, Bash]
---

# 文件头注释规范

文件头按语言统一管理：多数语言共用同一套六字段，字段名与规则固定；是否需要写文件头、使用什么注释符号、放在什么位置，按目标语言规范处理。具体语言写法见 `references/<语言>.md`。

```
@Author: <仓库配置的作者>
@Date: <创建时间>
@LastEditors: <仓库配置的作者>
@LastEditTime: <最后修改时间>
@FilePath: <相对路径>
@Description: <一句话描述文件职责>
```

## 语言参考

本技能只写跨语言通用规则。处理具体语言前，先读该语言的参考文档：

```text
reference 目录：本技能目录下 references/<语言>.md
```

当前已有语言参考见 `references/` 目录。没有对应语言参考时，按该语言通行注释规范处理，必要时补充参考文档。语言参考与本通用规则冲突时，以语言参考为准。

## 字段规则

- `Author`/`LastEditors` 用仓库配置作者：版本控制配置里的作者或提交账号；查不到就问，不要猜。
- 新建时六字段全写，`Author` 与 `LastEditors` 相同，`Date` 与 `LastEditTime` 相同。
- 改动已有文件只更新 `LastEditors` 与 `LastEditTime`，其余四字段保持原值。
- 时间写全 `YYYY-MM-DD HH:MM:SS`。
- `FilePath` 用反斜杠相对路径，如 `\src\example.ext`。
- `Description` 同一行一句话，写不出就留空。
- 已有文件头缺字段时补全到六字段，不重写已有值；裁剪注释时整块不动。

## 一键脚本

补头、更新头不要手写脚本，用 `${CLAUDE_PLUGIN_ROOT}/cli/header_comment.py`。

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/cli/header_comment.py apply --json '{"paths":["src"],"dryRun":true}'
python3 ${CLAUDE_PLUGIN_ROOT}/cli/header_comment.py list
python3 ${CLAUDE_PLUGIN_ROOT}/cli/header_comment.py schema apply
```

参数用 `--json '<JSON>'`、`--args-file <文件>`，或不传时从 stdin 读。成功写 JSON 到 stdout；`--pretty` 格式化输出。退出码 0 成功、2 参数或环境错误、1 执行错误，错误写 stderr。

- 目录批量先传 `"dryRun": true` 看清单，确认后再跑。
- `Description` 脚本无法推断：文件少用 `desc`，批量用 `descMap`（JSON 文件，键是相对仓库根的路径，如 `src/example.ext`）。不传则留空；不同语言对说明的额外用法见语言参考。
- 作者默认取仓库 `git config user.name`；创建时间取 git 首个提交，`LastEditTime` 取当前时间。文件搬过目录、git 追不到旧历史时，用 `dateMap` 按路径指定 `Date`。
- 已有完整六字段只改 `LastEditors`、`LastEditTime`；缺字段按原值补全；没有头才整块插入。重复执行不会重复插入头。
- 脚本按扩展名分发到语言处理器；各语言写不写文件头、注释符号、位置与声明文档补全行为见对应语言参考。

## 脚本结构与扩展语言

`cli/header_comment.py` 只做入口，实现按职责拆在 `cli/header_comment_tool/`：

| 模块 | 职责 |
|---|---|
| `cli.py` | 参数解析、JSON 输出、退出码 |
| `service.py` | 文件发现、按扩展名分发处理器、写入与 dry-run |
| `models.py` | 跨层共享的请求、结果与参数错误 |
| `registry.py` | 扩展名到语言处理器的注册表，重复注册立即报错 |
| `workspace.py` | 文件遍历、git 根目录、创建时间等仓库工具 |
| `languages/` | 语言处理器，模块带 `register(registry)` 时自动加载 |

新增语言不改 CLI、service 与 registry：

- 通用六字段文件头语言：在 `languages/file_header.py` 的 `DIALECT_EXTENSIONS` 增加扩展名。
- 自定义规则语言：在 `languages/` 新建模块，实现 `LanguageHandler` 并定义 `register(registry)`。`process` 只根据 `ProcessRequest` 返回 `ProcessResult` 与新文本，不直接读写磁盘。

## 注意

- 是否需要文件头、注释符号与位置由语言参考决定；不写文件头的语言不要强行补六字段。
- 文件头只回答"谁建的、谁最后改的、文件在哪、干什么"，不写业务口径与调用关系，那些放类内注释。
- 更新只按现有值改，不重写别人的作者与时间。
- 语言专属规则写进 `references/<语言>.md`，保持本文件只写通用规则。
