#!/usr/bin/env bash

# @Author: Himmeltala
# @Date: 2026-11-18 14:55:27
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-19 11:39:07
# @FilePath: \plugins\session-title\hooks\scripts\hook-common.sh
# @Description: 会话标题钩子的共用函数

# 钩子与 worker 共用：路径、输入解析、状态文件读写与从 transcript 取标题。
# 状态按会话存 key=value 文件；任何异常一律放行，避免堵住用户提问。

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATA_DIR="${CLAUDE_PLUGIN_DATA:-${XDG_CACHE_HOME:-$HOME/.cache}/claude-session-naming}"
INTERVAL="${SESSION_NAMING_INTERVAL:-4}"

case "$INTERVAL" in
  '' | *[!0-9]*) INTERVAL=4 ;;
esac
[ "$INTERVAL" -ge 1 ] || INTERVAL=1

# 输出钩子输入里的七个字段，用 NUL 分隔：事件名、会话 ID、transcript 路径、提问正文、
# 提问来源、当前标题、工作目录。bash 变量存不了 NUL，读取时用 mapfile。
parse_input() {
  local raw="$1"
  if command -v python3 >/dev/null 2>&1; then
    python3 -c '
import json, sys
try:
    d = json.load(sys.stdin)
except Exception:
    sys.exit(1)
keys = ("hook_event_name", "session_id", "transcript_path", "prompt", "source", "session_title", "cwd")
# 末尾补一个 NUL：最后一段常为空（比如没有 session_title），不补的话 mapfile 读不到它
sys.stdout.write("\0".join("" if d.get(k) is None else str(d.get(k)) for k in keys) + "\0")
' <<<"$raw" 2>/dev/null
  elif command -v jq >/dev/null 2>&1; then
    jq -j '[.hook_event_name // "", .session_id // "", .transcript_path // "",
            .prompt // "", .source // "", .session_title // "", .cwd // ""]
           | join("\u0000") + "\u0000"' \
      <<<"$raw" 2>/dev/null
  else
    return 1
  fi
}

# 标题写回会话。只有 hookSpecificOutput.sessionTitle 这一条路能让 Claude Code 改标题，
# 且只认 SessionStart 与 UserPromptSubmit 两个事件——本插件用的是后者。
emit_title() {
  local title="$1"
  if command -v python3 >/dev/null 2>&1; then
    python3 -c '
import json, sys
print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                         "sessionTitle": sys.argv[1]}}, ensure_ascii=False))
' "$title"
  elif command -v jq >/dev/null 2>&1; then
    jq -nc --arg t "$title" \
      '{hookSpecificOutput: {hookEventName: "UserPromptSubmit", sessionTitle: $t}}'
  fi
}

# 标题前缀用的项目名：取工作目录的最后一段。目录名就是项目名，不向上找 git 仓库，
# 也不读项目文件。根目录取不到名字时输出空串，不拼前缀。
project_name() { # 目录路径
  local path="${1:-}"
  path="${path//$'\n'/}"
  path="${path//$'\r'/}"
  path="${path%/}"
  path="${path##*/}"
  printf '%s' "$path"
}

# 会话标题统一写成「项目名:标题」。手动改名判据比对的是完整标题，所以前缀必须
# 和 pending、applied 一起存，回填时原样发出，不能在发出那一刻才拼。
compose_title() { # 项目名 标题
  if [ -n "${1:-}" ]; then
    printf '%s:%s' "$1" "$2"
  else
    printf '%s' "$2"
  fi
}

state_get() { # 文件 键
  [ -f "$1" ] || return 0
  sed -n "s/^$2=//p" "$1" 2>/dev/null | tail -n 1
}

# 先写临时文件再 mv，worker 与钩子同时动一个文件时不会读到写了一半的内容。
state_set() { # 文件 键 值
  local file="$1" key="$2" value="$3" tmp
  mkdir -p "$(dirname "$file")" 2>/dev/null || return 1
  tmp=$(mktemp "${file}.XXXXXX" 2>/dev/null) || return 1
  if [ -f "$file" ]; then
    grep -v "^${key}=" "$file" >"$tmp" 2>/dev/null || : >"$tmp"
  fi
  printf '%s=%s\n' "$key" "$value" >>"$tmp"
  mv -f "$tmp" "$file" 2>/dev/null || rm -f "$tmp"
}

# transcript 中最后一条 custom-title；与上次回填值比对以识别用户手动改名，只读末尾两千行。
# 建会话继承的标题由 inherited_title 单独识别。
last_custom_title() { # transcript
  [ -f "$1" ] || return 0
  if command -v python3 >/dev/null 2>&1; then
    tail -n 2000 -- "$1" 2>/dev/null | python3 -c '
import json, sys
last = ""
for line in sys.stdin:
    if "custom-title" not in line:
        continue
    try:
        d = json.loads(line)
    except Exception:
        continue
    if d.get("type") == "custom-title" and isinstance(d.get("customTitle"), str):
        last = d["customTitle"]
sys.stdout.write(last)
' 2>/dev/null
  elif command -v jq >/dev/null 2>&1; then
    tail -n 2000 -- "$1" 2>/dev/null |
      jq -R -r 'fromjson? | select(.type == "custom-title") | .customTitle' 2>/dev/null |
      tail -n 1
  fi
}

# transcript 首条记录是 custom-title 时返回该继承标题；首条记录不是标题时输出为空。
inherited_title() { # transcript
  [ -f "$1" ] || return 0
  if command -v python3 >/dev/null 2>&1; then
    head -n 5 -- "$1" 2>/dev/null | python3 -c '
import json, sys
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        entry = json.loads(line)
    except Exception:
        sys.exit(1)
    if entry.get("type") == "custom-title" and isinstance(entry.get("customTitle"), str):
        sys.stdout.write(entry["customTitle"])
    sys.exit(0)
' 2>/dev/null
  elif command -v jq >/dev/null 2>&1; then
    head -n 5 -- "$1" 2>/dev/null |
      jq -R -r 'fromjson? | select(.type == "custom-title") | .customTitle' 2>/dev/null |
      head -n 1
  fi
}
