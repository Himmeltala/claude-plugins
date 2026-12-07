#!/usr/bin/env python3

# @Author: Himmeltala
# @Date: 2026-12-07 21:58:08
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 22:04:06
# @FilePath: \plugins\sensitive-guard\hooks\scripts\guard.py
# @Description: 敏感信息护栏钩子：Read 改读等长脱敏副本，提示词命中时提醒模型不复述

"""敏感信息护栏钩子。

PreToolUse(Read)：先扫描目标文件，命中敏感规则时把读取目标换成等长的脱敏副本，
原文件不动，模型只看到 * 遮盖后的内容。
UserPromptSubmit：提示词命中时追加提醒，要求模型不复述这些值；提示词本身不改。

任何异常一律放行，不阻塞正常读取；设 SENSITIVE_GUARD_OFF=1 可整体关闭。
"""

import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

MAX_BYTES = 5 * 1024 * 1024
CACHE_TTL = 24 * 3600

# (标签, 正则, 要遮盖的分组；0 表示整个匹配)
SECRET_RULES = [
    ('密码或令牌', re.compile(
        r'(?i)(\b["\']?(?:password|passwd|pwd|passphrase|secret|token|api[_-]?key|'
        r'access[_-]?key|access[_-]?token|secret[_-]?key|private[_-]?key|'
        r'client[_-]?secret|auth(?:entication)?[_-]?token|credentials?|'
        r'authorization|cookie|session[_-]?id|csrf[_-]?token|xsrf[_-]?token|csrf|'
        r'xsrf|signature|salt)'
        r'["\']?\s*[:=]\s*["\']?)'
        r'([^\s"\',;(){}\[\]]{3,})(?=["\',;\s)}\]]|$)'), 2),
    ('连接串密码', re.compile(
        r'([A-Za-z][A-Za-z0-9+.-]*://[^/\s:@]+:)([^@\s/]{1,})@'), 2),
    ('认证头', re.compile(
        r'(?i)\b(Bearer|Basic|Token)\s+([A-Za-z0-9._~+/=-]{8,})'), 2),
    ('JWT', re.compile(
        r'\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}'), 0),
    ('云令牌', re.compile(
        r'(?:AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{20,}|xox[abpsr]-[A-Za-z0-9-]{10,}|'
        r'sk-[A-Za-z0-9]{20,})'), 0),
]

PII_RULES = [
    ('身份证号', re.compile(
        r'(?<!\d)(\d{6}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx])'
        r'(?!\d)'), 1),
    ('手机号', re.compile(r'(?<!\d)(1[3-9]\d{9})(?!\d)'), 1),
    ('银行卡号', re.compile(
        r'(?<!\d)(62\d{14,17}|4\d{15,18}|5[1-5]\d{14,17})(?!\d)'), 1),
    ('车牌号', re.compile(
        r'[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼使领]'
        r'[A-Z][A-Z0-9]{5,6}'), 0),
    ('邮箱', re.compile(
        r'([A-Za-z0-9._%+-]+)(@[A-Za-z0-9.-]+\.[A-Za-z]{2,})'), 1),
]

PEM = re.compile(
    r'(-----BEGIN [A-Z ]*PRIVATE KEY-----)(.*?)(-----END [A-Z ]*PRIVATE KEY-----)',
    re.S)

PLACEHOLDERS = ('$', '<', '{{', '%', 'null', 'none', 'true', 'false', 'undefined')


def is_placeholder(value):
    low = value.strip().lower()
    return not low or low.startswith(PLACEHOLDERS) or set(low) <= {'*', 'x', '.'}


def mask_group(match, group):
    whole = match.group(0)
    base = match.start()
    start, end = match.span(group)
    return whole[:start - base] + '*' * (end - start) + whole[end - base:]


def apply_rule(text, pattern, group):
    def repl(match):
        value = match.group(group)
        if group and is_placeholder(value):
            return match.group(0)
        return mask_group(match, group)
    new = pattern.sub(repl, text)
    return new, new != text


def mask_pem(text):
    def repl(match):
        body = match.group(2)
        return match.group(1) + ''.join(c if c in '\r\n' else '*' for c in body) \
            + match.group(3)
    new = PEM.sub(repl, text)
    return new, new != text


def mask_text(text):
    labels = []
    for label, pattern, group in SECRET_RULES + PII_RULES:
        text, changed = apply_rule(text, pattern, group)
        if changed:
            labels.append(label)
    text, changed = mask_pem(text)
    if changed:
        labels.append('私钥')
    return text, labels


def cache_dir():
    base = os.environ.get('CLAUDE_PLUGIN_DATA')
    if base:
        return Path(base) / 'sanitized'
    return Path.home() / '.cache' / 'claude-sensitive-guard' / 'sanitized'


def prune(directory):
    cutoff = time.time() - CACHE_TTL
    try:
        for item in directory.iterdir():
            if item.is_file() and item.stat().st_mtime < cutoff:
                item.unlink()
    except OSError:
        pass


def write_copy(path, text):
    directory = cache_dir()
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    name = hashlib.sha256(str(path.resolve()).encode('utf-8')).hexdigest()[:16]
    target = directory / f'{name}-{path.name}'
    target.write_text(text, encoding='utf-8')
    os.chmod(target, 0o600)
    prune(directory)
    return target


def log(path, labels):
    try:
        directory = cache_dir()
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        line = '%s\t%s\t%s\n' % (
            time.strftime('%Y-%m-%d %H:%M:%S'), path, ','.join(labels))
        with open(directory / 'guard.log', 'a', encoding='utf-8') as fh:
            fh.write(line)
        os.chmod(directory / 'guard.log', 0o600)
    except OSError:
        pass


def handle_read(payload):
    tool_input = payload.get('tool_input')
    if not isinstance(tool_input, dict):
        return
    raw = tool_input.get('file_path')
    if not isinstance(raw, str) or not raw:
        return
    path = Path(raw)
    try:
        if not path.is_file() or path.stat().st_size > MAX_BYTES:
            return
        data = path.read_bytes()
    except OSError:
        return
    if b'\x00' in data[:8192]:
        return
    try:
        text = data.decode('utf-8')
    except UnicodeDecodeError:
        return
    masked, labels = mask_text(text)
    if not labels:
        return
    copy = write_copy(path, masked)
    updated = dict(tool_input)
    updated['file_path'] = str(copy)
    print(json.dumps({
        'hookSpecificOutput': {
            'hookEventName': 'PreToolUse',
            'updatedInput': updated,
        },
    }, ensure_ascii=False))
    log(path, labels)


def handle_prompt(payload):
    prompt = payload.get('prompt')
    if not isinstance(prompt, str) or not prompt:
        return
    _, labels = mask_text(prompt)
    if not labels:
        return
    names = '、'.join(dict.fromkeys(labels))
    print(json.dumps({
        'systemMessage': f'提示词疑似含敏感信息（{names}），已提醒模型不复述。',
        'hookSpecificOutput': {
            'hookEventName': 'UserPromptSubmit',
            'additionalContext': (
                f'用户提示词含疑似敏感信息（{names}）。这些字符不得出现在回复的任何位置，'
                '包括解释、提醒、示例与说明；引用时整体写作 <REDACTED>，不留片段、'
                '不提示首尾字符，也不推测真实值。'
            ),
        },
    }, ensure_ascii=False))
    log('-', labels)


def main():
    if os.environ.get('SENSITIVE_GUARD_OFF'):
        return 0
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return 0
    event = payload.get('hook_event_name')
    try:
        if event == 'PreToolUse' and payload.get('tool_name') == 'Read':
            handle_read(payload)
        elif event == 'UserPromptSubmit':
            handle_prompt(payload)
    except Exception:
        return 0
    return 0


if __name__ == '__main__':
    sys.exit(main())
