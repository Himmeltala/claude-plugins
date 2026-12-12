---
name: git-commit
description: 当要提交或推送 git 代码、拉取远端、解决冲突时使用。触发词：提交、提交代码、git commit、推送、push、拉最新、git pull、冲突。
argument-hint: "[要提交的路径]"
allowed-tools: [Bash, Read, Grep, Glob]
---

# git 提交与推送

目录下有 `.git` 用本技能；有 `.svn` 用 `svn-commit`。

## 提交信息

`<type>: <描述>`，只有一行。type 必须是：`feat`、`fix`、`docs`、`style`、`refactor`、`chore`、`test`、`ci`、`revert`。

Conventional Commits 的 scope 与 `!` 可以用：`fix(doorRecord): ...`、`feat(api)!: ...`。多个 `-m`、引号跨行、`-F` 文件多行都会被钩子拦下。

## 流程：先拉最新，冲突清零，再提交或推送

1. `git fetch`，再看 `git status -sb`。
2. 落后或分叉：工作区干净时 `git pull --rebase`；有未提交改动先 `git stash push -u`，拉完 `git stash pop`。
3. 有冲突：打开文件清干净 `<<<<<<<`、`=======`、`>>>>>>>`，`git add` 后 `git rebase --continue`。
4. 冲突清零后，暂存本次相关文件并提交：

   ```bash
   git add <路径>
   git commit -m "<type>: <描述>"
   ```

5. 推送前再 `git fetch` 确认没有新提交；落后时先 `git pull --rebase`，再 `git push`。

## 钩子行为

- `PreToolUse` 钩子拦 `git commit` 与 `git push`：提交信息不合规，或本地落后、分叉时退出并给出处理步骤。
- 落后判定用 `git ls-remote`，只读远端引用，不改工作副本。
- 离线、无上游、缺 `python3`/`jq` 或解析失败时放行。
- 钩子不代为拉取、stash 或解冲突，这些步骤手工完成。

## 冲突取舍

同一处两边改成不同内容、无法共存时，不替用户选：把两侧内容、涉及文件与提交信息列清楚，让用户决定。放弃变基用 `git rebase --abort` 前先跟用户确认，它会丢掉变基过程中已解决的改动。

提交信息怎么写、分支怎么建、历史怎么改，按用户当次要求处理，本插件不另定规则。
