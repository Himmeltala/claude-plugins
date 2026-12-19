#!/usr/bin/env bash

# @Author: Himmeltala
# @Date: 2026-11-18 14:55:27
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-19 11:39:07
# @FilePath: \plugins\session-title\hooks\scripts\session-title.sh
# @Description: 用户提交消息时回填并触发标题生成

# UserPromptSubmit 钩子：回填上次生成的标题，并按间隔派后台 worker 生成下一次标题。
# 钩子只做状态读写，模型调用异步执行；任何异常一律放行，避免堵住用户提问。

set -uo pipefail

# shellcheck source=hook-common.sh
source "$(dirname "${BASH_SOURCE[0]}")/hook-common.sh"

main() {
  # 后台 worker 跑的是 claude -p，会重新触发本钩子，靠这个环境变量直接退出
  [ "${CLAUDE_SESSION_TITLE_WORKER:-}" = "1" ] && exit 0
  [ "${SESSION_NAMING_OFF:-}" = "1" ] && exit 0

  local raw
  raw=$(cat)
  [ -n "$raw" ] || exit 0

  local -a input=()
  mapfile -d '' -t input < <(parse_input "$raw")
  [ "${#input[@]}" -eq 7 ] || exit 0

  local session_id="${input[1]}" transcript="${input[2]}" source="${input[4]}" cwd="${input[6]}"
  [ -n "$session_id" ] || exit 0

  local state="$DATA_DIR/${session_id}.state"
  [ "$(state_get "$state" manual)" = "1" ] && exit 0

  local applied pending seen
  applied=$(state_get "$state" applied)
  pending=$(state_get "$state" pending)

  # 用户用 /rename 改过名就停手，本会话不再碰标题。
  # 建会话时继承来的标题不算用户改的，继续走后面的生成流程。
  seen=$(last_custom_title "$transcript")
  if [ -n "$seen" ] && [ "$seen" != "$applied" ] && [ "$seen" != "$pending" ]; then
    if [ "$(inherited_title "$transcript")" != "$seen" ]; then
      state_set "$state" manual 1
      exit 0
    fi
  fi

  local title=""
  if [ -n "$pending" ]; then
    title="$pending"
    state_set "$state" applied "$pending"
    state_set "$state" pending ""
  elif [ -n "$applied" ]; then
    title="$applied"
  fi
  [ -n "$title" ] && emit_title "$title"

  [ "${source:-user}" = "user" ] || exit 0
  [ -n "$transcript" ] && [ -f "$transcript" ] || exit 0

  # 计数到间隔才重新生成；还没有任何标题时第一轮就排期，别等用户问够四轮
  local counter last_run now due=0
  counter=$(state_get "$state" counter)
  case "$counter" in '' | *[!0-9]*) counter=0 ;; esac
  counter=$((counter + 1))

  last_run=$(state_get "$state" last_run)
  case "$last_run" in '' | *[!0-9]*) last_run=0 ;; esac
  now=$(date +%s)

  if [ -z "$applied" ] && [ -z "$pending" ] && [ "$counter" -ge 1 ]; then
    due=1
  elif [ "$counter" -ge "$INTERVAL" ]; then
    due=1
  fi
  # 两次生成之间至少隔两分钟，短会话不会反复起进程
  if [ "$due" = 1 ] && [ $((now - last_run)) -lt 120 ]; then
    due=0
  fi

  if [ "$due" != 1 ]; then
    state_set "$state" counter "$counter"
    exit 0
  fi

  state_set "$state" counter 0
  state_set "$state" last_run "$now"

  # 脱离父进程启动 worker，重定向加在整个子 shell 上，避免子 shell 持有钩子 stdout 管道。
  # 项目名在这里算好传入，worker 会把工作目录切到数据目录。
  local project
  project=$(project_name "${cwd:-$PWD}")
  ( cd "$DATA_DIR" && exec env CLAUDE_SESSION_TITLE_WORKER=1 \
    nohup bash "$SCRIPT_DIR/title-worker.sh" "$session_id" "$transcript" "$project" ) \
    >/dev/null 2>&1 </dev/null &

  exit 0
}

main
