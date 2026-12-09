---
name: header-comment
description: 新建或修改源文件，需要补齐或更新文件头注释时使用。除 Java 外的语言共用同一套六字段，只是注释符号随语言变；Java 不写文件头注释。触发词：文件头注释、头文件注释、补个文件头、加文件头、@Author 写谁、@Date、@LastEditors、@LastEditTime、@FilePath、@Description、文件头怎么写、新建文件要加头吗。
argument-hint: "[要处理的文件或目录]"
allowed-tools: [Read, Edit, Write, Grep, Glob, Bash]
---

# 文件头注释规范

除 Java 外的语言共用同一套六字段，顺序固定、缺一不可。各语言只换注释符号与放置位置，字段名与规则不变。Java 不写文件头注释，也不把这些字段并入类 Javadoc。

```
@Author: <仓库配置的作者>
@Date: <创建时间>
@LastEditors: <仓库配置的作者>
@LastEditTime: <最后修改时间>
@FilePath: <相对路径>
@Description: <一句话描述文件职责>
```

## 字段规则

- `Author`/`LastEditors` 用仓库配置作者：git 查 `git config user.name`，SVN 用提交账号；查不到就问，不要猜。
- 新建时六字段全写，`Author` 与 `LastEditors` 相同，`Date` 与 `LastEditTime` 相同。
- 改动已有文件只更新 `LastEditors` 与 `LastEditTime`，其余四字段保持原值。
- 时间写全 `YYYY-MM-DD HH:MM:SS`。
- `FilePath` 用反斜杠相对路径，如 `\src\App.vue`。
- `Description` 同一行一句话，写不出就留空。
- 已有文件头缺字段时补全到六字段，不重写已有值；裁剪注释时整块不动。

## 注释方言

| 语言或文件 | 包裹符号 | 位置 |
|---|---|---|
| Java | 不写 | 不处理，已有的独立头块删掉 |
| JS、TS、CSS | `/* ... */` | 文件首行 |
| HTML、Vue | `<!-- ... -->` | 文件首行 |
| 其他语言 | 该语言的块注释；没有块注释就用连续行注释 | 文件首行或类/模块声明前 |

```html
<!--
 * @Author: <仓库配置的作者>
 * @Date: 2026-07-14 01:46:05
 * @LastEditors: <仓库配置的作者>
 * @LastEditTime: 2026-08-05 08:48:17
 * @FilePath: \src\App.vue
 * @Description: <一句话描述文件职责>
-->
```

```js
/*
 * @Author: 张三
 * @Date: 2026-07-14 01:46:05
 * @LastEditors: 张三
 * @LastEditTime: 2026-08-05 08:48:17
 * @FilePath: \src\utils\request.js
 * @Description: 封装请求与错误处理
 */
```

```python
# @Author: 张三
# @Date: 2026-07-14 01:46:05
# @LastEditors: 张三
# @LastEditTime: 2026-08-05 08:48:17
# @FilePath: \scripts\check.py
# @Description: 校验插件清单
```

## 一键脚本

补头、更新头不要手写脚本，用插件根 `cli/header_comment.py`（技能目录上两级）。

```bash
python3 <插件根>/cli/header_comment.py apply --json '{"paths":["src"],"dryRun":true}'
python3 <插件根>/cli/header_comment.py list
python3 <插件根>/cli/header_comment.py schema apply
```

参数用 `--json '<JSON>'`、`--args-file <文件>`，或不传时从 stdin 读。成功写 JSON 到 stdout；`--pretty` 格式化输出。退出码 0 成功、2 参数或环境错误、1 执行错误，错误写 stderr。

- 目录批量先传 `"dryRun": true` 看清单，确认后再跑。
- `Description` 脚本无法推断：文件少用 `desc`，批量用 `descMap`（JSON 文件，键是相对仓库根的路径，如 `src/App.vue`）。不传则留空。
- 作者默认取仓库 `git config user.name`；创建时间取 git 首个提交，`LastEditTime` 取当前时间。文件搬过目录、git 追不到旧历史时，用 `dateMap` 按路径指定 `Date`。
- 已有完整六字段只改 `LastEditors`、`LastEditTime`；缺字段按原值补全；没有头才整块插入。重复执行不会重复插入头。
- Java 文件跳过，不写也不改。HTML、Vue 在文件首行；Python、Shell 在 shebang 之后；其余按语言注释符插在首行。

## 注意

- Java 不写文件头注释，不并入类 Javadoc；见到独立头块就删掉，类 Javadoc 保持原样。
- 六个标签不是标准 Javadoc 标签，只在非 Java 文件里用。
- 文件头只回答"谁建的、谁最后改的、文件在哪、干什么"，不写业务口径与调用关系，那些放类内注释。
- 更新只按现有值改，不重写别人的作者与时间。
