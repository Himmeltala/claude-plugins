# @Author: Himmeltala
# @Date: 2026-12-15 12:57:04
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-15 12:57:57
# @FilePath: \plugins\comments\cli\header_comment_tool\languages\java.py
# @Description: Java 词法扫描与类声明多行 Javadoc 处理器。

"""Java 类声明多行 Javadoc 处理器。"""

import re
from dataclasses import dataclass
from typing import List, Mapping, Optional

from ..models import ProcessRequest, ProcessResult, STATUS_ADD, STATUS_OK, STATUS_SKIP
from .base import LanguageHandler


JAVA_TYPE_KEYWORDS = {'class', 'interface', 'enum', 'record'}
JAVA_MODIFIERS = {
    'public', 'protected', 'private', 'abstract', 'static', 'final',
    'strictfp', 'sealed',
}


@dataclass(frozen=True)
class JavaToken:
    kind: str
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class JavaTypeDeclaration:
    name: str
    insert_offset: int
    indent: str
    has_javadoc: bool


def tokenize_java(text: str) -> List[JavaToken]:
    """轻量扫描 Java 词法，跳过注释、字符串与字符字面量里的伪关键字。"""
    tokens = []
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char.isspace():
            index += 1
            continue
        if text.startswith('//', index):
            end = text.find('\n', index)
            end = length if end == -1 else end
            tokens.append(JavaToken('comment_line', text[index:end], index, end))
            index = end
            continue
        if text.startswith('/*', index):
            end = text.find('*/', index + 2)
            end = length if end == -1 else end + 2
            body = text[index:end]
            javadoc = body.startswith('/**') and not body.startswith('/**/')
            tokens.append(JavaToken('javadoc' if javadoc else 'comment_block', body, index, end))
            index = end
            continue
        if text.startswith('"""', index):
            end = index + 3
            while end < length:
                if text[end] == '\\':
                    end += 2
                    continue
                if text.startswith('"""', end):
                    end += 3
                    break
                end += 1
            tokens.append(JavaToken('string', text[index:end], index, min(end, length)))
            index = min(end, length)
            continue
        if char in ('"', "'"):
            end = index + 1
            while end < length:
                if text[end] == '\\':
                    end += 2
                    continue
                if text[end] == char:
                    end += 1
                    break
                if char == '"' and text[end] == '\n':
                    break
                end += 1
            tokens.append(JavaToken('string' if char == '"' else 'char',
                                    text[index:end], index, min(end, length)))
            index = min(end, length)
            continue
        if char.isdigit():
            end = index + 1
            while end < length and (text[end].isalnum() or text[end] in '._'):
                end += 1
            if end < length and text[end] in '+-' and end > index and text[end - 1] in 'eEpP':
                end += 1
                while end < length and text[end].isdigit():
                    end += 1
            tokens.append(JavaToken('number', text[index:end], index, end))
            index = end
            continue
        if char.isalpha() or char in '_$':
            end = index + 1
            while end < length and (text[end].isalnum() or text[end] in '_$'):
                end += 1
            tokens.append(JavaToken('word', text[index:end], index, end))
            index = end
            continue
        tokens.append(JavaToken('symbol', char, index, index + 1))
        index += 1
    return tokens


def match_backward(significant: List[JavaToken], close_index: int) -> Optional[int]:
    pairs = {')': '(', '}': '{', ']': '['}
    close = significant[close_index].text
    open_char = pairs[close]
    depth = 1
    index = close_index - 1
    while index >= 0:
        text = significant[index].text
        if text == close:
            depth += 1
        elif text == open_char:
            depth -= 1
            if depth == 0:
                return index
        index -= 1
    return None


def declaration_start(significant: List[JavaToken], keyword_index: int) -> int:
    """把类声明起点前移到注解与修饰符之前，Javadoc 必须放在它们前面。"""
    start = keyword_index
    if significant[keyword_index].text == 'interface' and start > 0 \
            and significant[start - 1].text == '@':
        start -= 1
    while start > 0:
        prev = start - 1
        token = significant[prev]
        if token.kind == 'word':
            if token.text == 'sealed' and prev - 2 >= 0 and significant[prev - 1].text == '-' \
                    and significant[prev - 2].kind == 'word' and significant[prev - 2].text == 'non':
                start = prev - 2
                continue
            if token.text in JAVA_MODIFIERS:
                start = prev
                continue
            name_start = prev
            while name_start - 2 >= 0 and significant[name_start - 1].text == '.' \
                    and significant[name_start - 2].kind == 'word':
                name_start -= 2
            if name_start - 1 >= 0 and significant[name_start - 1].text == '@':
                start = name_start - 1
                continue
            break
        if token.text in (')', '}', ']'):
            open_index = match_backward(significant, prev)
            if open_index is None:
                break
            name_end = open_index - 1
            if name_end >= 0 and significant[name_end].kind == 'word':
                name_start = name_end
                while name_start - 2 >= 0 and significant[name_start - 1].text == '.' \
                        and significant[name_start - 2].kind == 'word':
                    name_start -= 2
                if name_start - 1 >= 0 and significant[name_start - 1].text == '@':
                    start = name_start - 1
                    continue
            break
        break
    return start


def has_preceding_javadoc(all_tokens: List[JavaToken], raw_index: int) -> bool:
    index = raw_index - 1
    while index >= 0 and all_tokens[index].kind.startswith(('comment', 'javadoc')):
        if all_tokens[index].kind == 'javadoc':
            return True
        index -= 1
    return False


def find_java_types(text: str) -> List[JavaTypeDeclaration]:
    """返回类声明名称、插入位置与是否已有 Javadoc。"""
    all_tokens = tokenize_java(text)
    significant_indices = [index for index, token in enumerate(all_tokens)
                           if not token.kind.startswith(('comment', 'javadoc'))]
    significant = [all_tokens[index] for index in significant_indices]
    declarations = []
    for index, token in enumerate(significant):
        if token.kind != 'word' or token.text not in JAVA_TYPE_KEYWORDS:
            continue
        if index + 1 >= len(significant) or significant[index + 1].kind != 'word':
            continue
        if token.text == 'record':
            if index + 2 >= len(significant) or significant[index + 2].text not in ('(', '<'):
                continue
        if index > 0 and significant[index - 1].text == '.':
            continue
        name = significant[index + 1].text
        start_index = declaration_start(significant, index)
        start_token = significant[start_index]
        raw_index = significant_indices[start_index]
        line_start = text.rfind('\n', 0, start_token.start) + 1
        prefix = text[line_start:start_token.start]
        indent_match = re.match(r'[ \t]*', prefix)
        indent = indent_match.group(0) if indent_match else ''
        declarations.append(JavaTypeDeclaration(
            name=name,
            insert_offset=line_start,
            indent=indent,
            has_javadoc=has_preceding_javadoc(all_tokens, raw_index),
        ))
    return declarations


def class_description(desc_map: Mapping[str, str], rel: str, class_name: str,
                      file_desc: str) -> str:
    if desc_map:
        windows_rel = rel.replace('/', '\\')
        keys = [f'{rel}#{class_name}', f'{windows_rel}#{class_name}']
        for key in keys:
            value = desc_map.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return (file_desc or '').strip()


def format_java_javadoc(indent: str, description: str) -> str:
    text = description.replace('\r\n', '\n').replace('\r', '\n').replace('*/', '*&#47;')
    body_lines = []
    for line in text.split('\n'):
        line = line.rstrip()
        body_lines.append(f'{indent} * {line}' if line else f'{indent} *')
    return f'{indent}/**\n' + '\n'.join(body_lines) + f'\n{indent} */\n'


class JavaClassJavadocHandler(LanguageHandler):
    """为缺少 Javadoc 的 Java 类型声明补多行类说明。"""

    name = 'java-class-javadoc'
    extensions = ('java',)
    requires_author = False

    def process(self, request: ProcessRequest) -> ProcessResult:
        declarations = find_java_types(request.text)
        if not declarations:
            return ProcessResult(STATUS_SKIP, '未找到类声明')
        missing = [declaration for declaration in declarations
                   if not declaration.has_javadoc]
        if not missing:
            return ProcessResult(STATUS_OK, '已是最新')
        names = '、'.join(declaration.name for declaration in missing)
        result = request.text
        for declaration in sorted(missing, key=lambda item: item.insert_offset, reverse=True):
            description = class_description(
                request.desc_map, request.rel, declaration.name, request.desc)
            if not description:
                description = f'{declaration.name} 类。'
            block = format_java_javadoc(declaration.indent, description)
            result = result[:declaration.insert_offset] + block + result[declaration.insert_offset:]
        return ProcessResult(STATUS_ADD, f'新增类 Javadoc（{names}）', result)


def register(registry) -> None:
    registry.register(JavaClassJavadocHandler())
