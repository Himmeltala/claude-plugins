---
name: header-comment
description: 新建或修改任意语言的源文件，需要补齐或更新文件头注释时使用。所有语言共用同一套六字段，只是注释符号随语言变。触发词：文件头注释、头文件注释、补个文件头、加文件头、类头注释、类头 Javadoc、@Author 写谁、@Date、@LastEditors、@LastEditTime、@FilePath、@Description、文件头怎么写、新建文件要加头吗。
argument-hint: "[要处理的文件或目录]"
allowed-tools: [Read, Edit, Write, Grep, Glob, Bash]
---

# 文件头注释规范

所有语言同一套六字段，顺序固定、缺一不可。各语言只换注释符号与放置位置，字段名与规则不变。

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
| Java | `/** ... */` | 类声明前，每个顶层类一块 |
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

```java
/**
 * @Author: 张三
 * @Date: 2026-07-14 01:46:05
 * @LastEditors: 张三
 * @LastEditTime: 2026-08-05 08:48:17
 * @FilePath: \src\main\java\com\example\RemindMessageService.java
 * @Description: 提醒消息服务，负责未读数量统计与标记已读
 */
public class RemindMessageService {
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

## 注意

- 六个标签不是标准 Javadoc 标签，Java 项目跑 `javadoc` 会报 unknown tag；项目不产出 Javadoc、只做 IDE 内查看时无影响。
- 文件头只回答"谁建的、谁最后改的、文件在哪、干什么"，不写业务口径与调用关系，那些放类内注释。
- 更新只按现有值改，不重写别人的作者与时间。
