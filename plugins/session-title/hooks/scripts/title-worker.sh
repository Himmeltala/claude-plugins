#!/usr/bin/env bash

# @Author: Himmeltala
# @Date: 2026-11-18 14:55:27
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-19 11:38:19
# @FilePath: \plugins\session-title\hooks\scripts\title-worker.sh
# @Description: 后台调用 claude 生成会话标题

# 后台概括当前会话，将标题写入状态文件的 pending 字段，供下一次提问回填。
# 无状态调用 claude -p，工作目录切到数据目录以隔离项目上下文；任何异常静默退出。

set -uo pipefail

# shellcheck source=hook-common.sh
source "$(dirname "${BASH_SOURCE[0]}")/hook-common.sh"

export CLAUDE_SESSION_TITLE_WORKER=1

session_id="${1:-}"
transcript="${2:-}"
project="${3:-}"
[ -n "$session_id" ] && [ -f "$transcript" ] || exit 0

state="$DATA_DIR/${session_id}.state"

# 上一个 worker 还在跑时直接退，避免同一会话并发两路模型调用
running=$(state_get "$state" running)
case "$running" in '' | *[!0-9]*) running=0 ;; esac
now=$(date +%s)
[ $((now - running)) -lt 180 ] && [ "$running" -ne 0 ] && exit 0

state_set "$state" running "$now"
trap 'state_set "$state" running 0' EXIT

prompt=$(python3 "$SCRIPT_DIR/build-prompt.py" "$transcript" 2>/dev/null) || exit 0
[ -n "$prompt" ] || exit 0

model_args=()
[ -n "${SESSION_NAMING_MODEL:-}" ] && model_args=(--model "$SESSION_NAMING_MODEL")

command -v claude >/dev/null 2>&1 || exit 0
if command -v timeout >/dev/null 2>&1; then
  runner=(timeout 90 claude)
else
  runner=(claude)
fi

raw=$(cd "$DATA_DIR" && "${runner[@]}" -p "$prompt" --no-session-persistence \
  --output-format text "${model_args[@]}" </dev/null 2>/dev/null) || exit 0
[ -n "$raw" ] || exit 0

title=$(printf '%s' "$raw" | python3 "$SCRIPT_DIR/clean-title.py" 2>/dev/null) || exit 0
[ -n "$title" ] || exit 0

# 存进去的就是最终标题，前缀一起算。钩子回填、手动改名判据都拿这同一个值比对。
title=$(compose_title "$project" "$title")

# 与当前标题相同就不写，免得每一轮都白改一次
applied=$(state_get "$state" applied)
[ "$title" = "$applied" ] && exit 0

state_set "$state" pending "$title"
