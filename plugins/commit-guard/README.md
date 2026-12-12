# commit-guard

把版本控制约束在两个点上：提交信息格式、提交前与远端同步。

git 与 svn 都管，按工作副本目录下有没有 `.svn` 或 `.git` 分流；分支、回滚等其余用法不干预。

## 组件

| 组件 | 类型 | 作用 |
|---|---|---|
| `git-commit` | 技能 | git 提交信息格式；提交与推送前拉取、冲突清零 |
| `svn-commit` | 技能 | svn 提交信息格式；提交前 `svn update`、冲突清零 |
| `git-commit-guard` | 钩子 | 拦 `git commit`：信息不合规、落后或分叉；拦 `git push`：落后或分叉 |
| `svn-commit-guard` | 钩子 | 拦 `svn commit`：信息不合规、落后于服务器或有未解决冲突 |

## 安装

```bash
claude plugin install commit-guard@himmeltala-claude-plugins
```

项目级安装（`-s project`）与更新方式见仓库根目录的 `README.md`。

## 使用

- 说「提交」「推送」「拉最新」「冲突了」：触发对应技能。
- `/commit-guard:git-commit`、`/commit-guard:svn-commit`：显式调用。
- 钩子常驻，无需触发；`git commit`、`git push`、`svn commit` 一执行就检查。

## 拦截规则

- **提交信息**：必须一行，写成 `<type>: <描述>`；type 限 `feat`、`fix`、`docs`、`style`、`refactor`、`chore`、`test`、`ci`、`revert`。
- **git 同步**：本地落后或分叉于上游时，拦下 `git commit` 与 `git push`。
- **svn 同步**：工作副本落后于服务器，或 `svn status` 仍有 `C` 冲突时，拦下 `svn commit`。
- 钩子只拦不改。判定无法完成时放行：git 离线或无上游、缺少 `python3`/`jq` 都会放行；svn 服务器不可达时退化为只查本地冲突。
- 拦截提示会给出拉取、解冲突与重试的顺序。
