# @Author: Himmeltala
# @Date: 2026-12-15 12:57:04
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-15 12:57:57
# @FilePath: \plugins\comments\cli\header_comment_tool\service.py
# @Description: apply 用例编排：文件发现、处理器分发、写入与 dry-run 控制。

"""apply 用例编排：文件发现、处理器分发、读写与 dry-run。"""

from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .languages import build_registry
from .models import (
    ApplyOptions,
    ParamError,
    ProcessRequest,
    ProcessResult,
    WRITE_STATUSES,
)
from .registry import LanguageRegistry
from .languages.base import LanguageHandler
from .workspace import creation_time, git_root, iter_files, rel_path, run


def format_action(status: str, target: str, detail: str, dry_run: bool) -> str:
    line = f'{status:<6} {target}: {detail}'
    if dry_run and status in WRITE_STATUSES:
        return '(dry)  ' + line
    return line


class ApplyService:
    """把 ApplyOptions 分发给注册的语言处理器并产出动作清单。"""

    def __init__(self, registry: Optional[LanguageRegistry] = None):
        self._registry = registry if registry is not None else build_registry()

    def apply(self, options: ApplyOptions) -> Dict[str, object]:
        files: List[Tuple[Path, LanguageHandler]] = []
        for path in iter_files(options.paths):
            handler = self._registry.handler_for(path)
            if handler is not None and path.is_file():
                files.append((path, handler))
        if not files:
            return {'ok': True, 'count': 0, 'actions': [],
                    'note': '没有找到可处理源码文件'}
        if options.desc and len(files) > 1:
            raise ParamError('desc 只能用于单个文件，多个文件请用 descMap')

        groups: Dict[Optional[Path], List[Tuple[Path, LanguageHandler]]] = {}
        for path, handler in files:
            groups.setdefault(git_root(path.parent), []).append((path, handler))

        actions: List[str] = []
        for root, items in groups.items():
            requires_author = any(handler.requires_author for _, handler in items)
            author = options.author
            if requires_author and not author and root is not None:
                author = run(['git', '-C', str(root), 'config', 'user.name'])
            if requires_author and not author:
                raise ParamError('缺少作者：传 author，或在 git 仓库内配置 user.name')

            for path, handler in items:
                rel = rel_path(path, root)
                desc = (options.desc_map.get(rel)
                        or options.desc_map.get(rel.replace('\\', '/'))
                        or options.desc)
                date_override = (options.date_map.get(rel)
                                 or options.date_map.get(rel.replace('\\', '/')))
                try:
                    text = path.read_text(encoding='utf-8')
                except (UnicodeDecodeError, OSError) as exc:
                    actions.append(format_action(
                        'skip', str(path),
                        f'非 UTF-8 文本或不可读（{exc.__class__.__name__}）', False))
                    continue

                request = ProcessRequest(
                    path=path,
                    text=text,
                    rel=rel,
                    root=root,
                    author=author,
                    now=options.now,
                    desc=desc or '',
                    desc_map=options.desc_map,
                    date_override=date_override,
                    creation_time=lambda target=path, base=root, relative=rel:
                        creation_time(target, base, relative),
                )
                try:
                    result = handler.process(request)
                except Exception as exc:
                    raise RuntimeError(
                        f'处理文件失败 {rel}（{handler.name}）：{exc}') from exc
                self._commit(path, result, options.dry_run)
                actions.append(format_action(
                    result.status, rel, result.detail, options.dry_run))

        return {'ok': True, 'count': len(actions), 'actions': actions}

    @staticmethod
    def _commit(path, result: ProcessResult, dry_run: bool) -> None:
        if result.status not in WRITE_STATUSES:
            return
        if result.updated_text is None:
            raise RuntimeError(f'处理器返回 {result.status} 但没有提供新文本：{path}')
        if not dry_run:
            path.write_text(result.updated_text, encoding='utf-8')
