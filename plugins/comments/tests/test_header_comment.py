# @Author: Himmeltala
# @Date: 2026-12-09 11:00:00
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-15 12:51:44
# @FilePath: \plugins\comments\tests\test_header_comment.py
# @Description: 文件头注释 CLI 单元测试：JSON 参数、dry-run、写入与错误码。

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLI = HERE.parent / 'cli' / 'header_comment.py'


def run(args):
    return subprocess.run([sys.executable, str(CLI), *args], capture_output=True,
                          text=True, encoding='utf-8')


def run_apply(params):
    return run(['apply', '--json', json.dumps(params, ensure_ascii=False)])


class TestHeaderComment(unittest.TestCase):
    def test_list_and_schema(self):
        proc = run(['list'])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual([item['name'] for item in json.loads(proc.stdout)], ['apply'])
        proc = run(['schema', 'apply'])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)['required'], ['paths'])

    def test_dry_run_does_not_write(self):
        with tempfile.TemporaryDirectory() as d:
            file = Path(d) / 'a.py'
            file.write_text('import os\n', encoding='utf-8')
            proc = run_apply({
                'paths': [str(file)], 'author': 'Test',
                'now': '2026-12-09 11:00:00', 'dryRun': True,
            })
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data['count'], 1)
            self.assertIn('(dry)', data['actions'][0])
            self.assertEqual(file.read_text(encoding='utf-8'), 'import os\n')

    def test_apply_inserts_header_once(self):
        with tempfile.TemporaryDirectory() as d:
            file = Path(d) / 'a.py'
            file.write_text('import os\n', encoding='utf-8')
            params = {
                'paths': [str(file)], 'author': 'Test',
                'now': '2026-12-09 11:00:00', 'desc': '示例',
            }
            proc = run_apply(params)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            text = file.read_text(encoding='utf-8')
            self.assertIn('@Author: Test', text)
            self.assertIn('@Description: 示例', text)
            self.assertEqual(text.count('@Author:'), 1)
            proc = run_apply(params)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(file.read_text(encoding='utf-8').count('@Author:'), 1)


    def test_java_adds_class_javadoc_without_file_header(self):
        with tempfile.TemporaryDirectory() as d:
            file = Path(d) / 'Demo.java'
            file.write_text(
                'package com.example;\n\n@Deprecated\npublic class Demo {\n'
                '    private String text = "class Fake";\n'
                '    // class InComment\n'
                '    void run() {\n'
                '        int record = 1;\n'
                '        Class<?> type = Demo.class;\n'
                '    }\n'
                '}\n', encoding='utf-8')
            params = {
                'paths': [str(file)], 'author': 'Test',
                'now': '2026-12-09 11:00:00', 'desc': '演示类。',
            }
            proc = run_apply(params)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            text = file.read_text(encoding='utf-8')
            self.assertIn('/**\n * 演示类。\n */\n@Deprecated\npublic class Demo', text)
            self.assertNotIn('@Author:', text)
            self.assertNotIn('@FilePath:', text)
            self.assertEqual(text.count('/**'), 1)
            proc = run_apply(params)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn('已是最新', proc.stdout)
            self.assertEqual(file.read_text(encoding='utf-8').count('/**'), 1)

    def test_java_handles_multiple_types_and_per_class_description(self):
        with tempfile.TemporaryDirectory() as d:
            file = Path(d) / 'Types.java'
            source = (
                'public interface Alpha {\n}\n\n'
                'enum Beta {\n}\n\n'
                'record Gamma(int size) {\n}\n\n'
                '@interface Delta {\n}\n')
            file.write_text(source, encoding='utf-8')
            desc_map = Path(d) / 'desc.json'
            desc_map.write_text(json.dumps({
                f'{file.as_posix()}#Gamma': '单个类型说明。',
            }, ensure_ascii=False), encoding='utf-8')
            proc = run_apply({
                'paths': [str(file)], 'author': 'Test',
                'now': '2026-12-09 11:00:00', 'desc': '类型集合。',
                'descMap': str(desc_map),
            })
            self.assertEqual(proc.returncode, 0, proc.stderr)
            text = file.read_text(encoding='utf-8')
            self.assertIn('/**\n * 类型集合。\n */\npublic interface Alpha', text)
            self.assertIn('/**\n * 类型集合。\n */\nenum Beta', text)
            self.assertIn('/**\n * 单个类型说明。\n */\nrecord Gamma', text)
            self.assertIn('/**\n * 类型集合。\n */\n@interface Delta', text)
            self.assertEqual(text.count('/**'), 4)

    def test_java_keeps_existing_javadoc_and_handles_nested_type(self):
        with tempfile.TemporaryDirectory() as d:
            file = Path(d) / 'Service.java'
            file.write_text(
                '/**\n * 已有说明。\n */\n@Service\npublic class Service {\n'
                '    @SuppressWarnings({"a", "b"})\n'
                '    static final class Inner {\n    }\n}\n', encoding='utf-8')
            proc = run_apply({
                'paths': [str(file)], 'author': 'Test',
                'now': '2026-12-09 11:00:00',
            })
            self.assertEqual(proc.returncode, 0, proc.stderr)
            text = file.read_text(encoding='utf-8')
            self.assertEqual(text.count('/**'), 2)
            self.assertIn('/**\n * 已有说明。\n */\n@Service\npublic class Service', text)
            self.assertIn('    /**\n     * Inner 类。\n     */\n    @SuppressWarnings({"a", "b"})\n    static final class Inner', text)

    def test_java_dry_run_does_not_write(self):
        with tempfile.TemporaryDirectory() as d:
            file = Path(d) / 'Dry.java'
            source = 'public class Dry {\n}\n'
            file.write_text(source, encoding='utf-8')
            proc = run_apply({
                'paths': [str(file)], 'author': 'Test',
                'now': '2026-12-09 11:00:00', 'dryRun': True,
            })
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)
            self.assertIn('(dry)', data['actions'][0])
            self.assertIn('Dry', data['actions'][0])
            self.assertEqual(file.read_text(encoding='utf-8'), source)

    def test_missing_paths_is_usage_error(self):
        proc = run_apply({})
        self.assertEqual(proc.returncode, 2)
        self.assertIn('paths', proc.stderr)

    def test_unknown_command_is_usage_error(self):
        proc = run(['no-such-command'])
        self.assertEqual(proc.returncode, 2)
        self.assertIn('未知命令', proc.stderr)


if __name__ == '__main__':
    unittest.main()
