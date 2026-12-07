# comment-conventions

团队注释规范插件：注释怎么留、怎么清。

## 组件

| 组件 | 类型 | 作用 |
|---|---|---|
| `comment-trimming` | 技能 | 代码内部注释的写法与裁剪：默认不写、只讲本段代码、行内注释一行最多两行、函数文档注释一律多行 Javadoc、字段与常量用 `//`、编辑文件时整文件顺手清干净 |
| `header-comment` | 技能 | 文件头：除 Java 外共用六字段（Author、Date、LastEditors、LastEditTime、FilePath、Description），注释符号随语言变；Java 不写；附带 `scripts/header_comment.py` 批量补齐/更新 |

## 安装

```bash
claude plugin install comment-conventions@himmeltala-claude-plugins
```

只想在部分项目里启用时，在该项目目录下加 `-s project` 装到项目级：

```bash
claude plugin install comment-conventions@himmeltala-claude-plugins -s project
```

市场源地址与更新方式见仓库根目录的 `README.md`。

## 使用

- 说"注释太乱帮我清一下"：走 `comment-trimming` 的裁剪规则
- 说"把 xxx 模块的注释批量清掉"：走 `comment-trimming` 的存量清理流程
- `/comment-conventions:comment-trimming`：显式走一遍规则
- 说"文件头怎么写"、"类头 Javadoc 怎么写"、"@Author 写谁"：触发 `header-comment`

注释的篇幅、符号约束与格式以本插件规则为准。
