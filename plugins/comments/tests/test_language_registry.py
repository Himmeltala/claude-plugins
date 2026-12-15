# @Author: Himmeltala
# @Date: 2026-12-15 12:57:19
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-15 12:57:57
# @FilePath: \plugins\comments\tests\test_language_registry.py
# @Description: 语言注册表与可插拔处理器的单元测试。

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'cli'))

from header_comment_tool.languages import build_registry  # noqa: E402  # pyright: ignore[reportMissingImports]
from header_comment_tool.languages.base import LanguageHandler  # noqa: E402  # pyright: ignore[reportMissingImports]
from header_comment_tool.models import (  # noqa: E402  # pyright: ignore[reportMissingImports]
    ApplyOptions,
    ProcessRequest,
    ProcessResult,
    STATUS_ADD,
)
from header_comment_tool.registry import LanguageRegistry  # noqa: E402  # pyright: ignore[reportMissingImports]
from header_comment_tool.service import ApplyService  # noqa: E402  # pyright: ignore[reportMissingImports]


class SampleLanguageHandler(LanguageHandler):
    name = 'sample-language'
    extensions = ('sample',)
    requires_author = False

    def process(self, request: ProcessRequest) -> ProcessResult:
        return ProcessResult(STATUS_ADD, '新增样例行', '// sample\n' + request.text)


class TestLanguageRegistry(unittest.TestCase):
    def test_build_registry_dispatches_by_extension(self):
        registry = build_registry()
        self.assertEqual(registry.handler_for(Path('Demo.java')).name, 'java-class-javadoc')
        self.assertFalse(registry.handler_for(Path('Demo.java')).requires_author)
        self.assertEqual(registry.handler_for(Path('app.py')).name, 'file-header-hash')
        self.assertEqual(registry.handler_for(Path('App.vue')).name, 'file-header-html')
        self.assertEqual(registry.handler_for(Path('query.sql')).name, 'file-header-dash')
        self.assertEqual(registry.handler_for(Path('main.go')).name, 'file-header-slash')
        self.assertIsNone(registry.handler_for(Path('README.md')))
        self.assertIsNone(registry.handler_for(Path('Makefile')))

    def test_duplicate_extension_registration_fails_fast(self):
        registry = LanguageRegistry()
        registry.register(SampleLanguageHandler())
        with self.assertRaises(ValueError) as context:
            registry.register(SampleLanguageHandler())
        self.assertIn('重复注册', str(context.exception))

    def test_custom_handler_works_without_core_changes(self):
        registry = LanguageRegistry()
        registry.register(SampleLanguageHandler())
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / 'note.sample'
            file.write_text('hello\n', encoding='utf-8')
            options = ApplyOptions(
                paths=(str(file),),
                author='',
                desc='',
                desc_map={},
                date_map={},
                dry_run=False,
                now='2026-12-15 00:00:00',
            )
            result = ApplyService(registry).apply(options)
            self.assertEqual(result['count'], 1)
            self.assertEqual(file.read_text(encoding='utf-8'), '// sample\nhello\n')
            self.assertTrue(result['actions'][0].startswith('add    '))

    def test_custom_handler_respects_dry_run(self):
        registry = LanguageRegistry()
        registry.register(SampleLanguageHandler())
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / 'note.sample'
            file.write_text('hello\n', encoding='utf-8')
            options = ApplyOptions(
                paths=(str(file),),
                author='',
                desc='',
                desc_map={},
                date_map={},
                dry_run=True,
                now='2026-12-15 00:00:00',
            )
            result = ApplyService(registry).apply(options)
            self.assertEqual(file.read_text(encoding='utf-8'), 'hello\n')
            self.assertTrue(result['actions'][0].startswith('(dry)  add    '))


if __name__ == '__main__':
    unittest.main()
