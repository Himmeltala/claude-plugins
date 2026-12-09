# @Author: Himmeltala
# @Date: 2026-12-09 11:00:00
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-09 11:00:00
# @FilePath: \plugins\comment-conventions\tests\test_header_comment.py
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
