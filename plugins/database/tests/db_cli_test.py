# @Author: Himmeltala
# @Date: 2026-12-02 13:02:41
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:52:41
# @FilePath: \plugins\database\tests\db_cli_test.py
# @Description: 数据库 CLI 单元测试，覆盖命令清单、连接解析、连接文件管理与错误处理。
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLI = HERE.parent / 'cli' / 'db.py'
JAR = HERE.parent / 'tools' / 'DbCli.jar'
COMMANDS = [
    'add-connection',
    'describe-table',
    'execute',
    'list-connections',
    'list-schemas',
    'list-tables',
    'ping',
    'query',
    'remove-connection',
]

EMPTY_CONFIG = Path(tempfile.mkdtemp(prefix='db-cli-')) / 'connections.json'


def run(args, config_file=EMPTY_CONFIG):
    env = {**os.environ, 'DB_CONNECTIONS': '', 'DB_CONFIG_FILE': str(config_file)}
    return subprocess.run([sys.executable, str(CLI), *args], capture_output=True,
                          text=True, encoding='utf-8', env=env)


def run_json(command, payload, config_file=EMPTY_CONFIG):
    proc = run([command, '--json', json.dumps(payload, ensure_ascii=False)], config_file)
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        data = None
    return proc, data


class TestCli(unittest.TestCase):
    def test_list_reports_all_commands(self):
        proc = run(['list'])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(sorted(item['name'] for item in json.loads(proc.stdout)), COMMANDS)

    def test_schema_requires_sql_for_query(self):
        proc = run(['schema', 'query'])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)['required'], ['sql'])

    def test_unknown_command_is_usage_error(self):
        proc = run(['no-such-command'])
        self.assertEqual(proc.returncode, 2)
        self.assertIn('未知命令', proc.stderr)

    def test_malformed_json_is_usage_error(self):
        proc = run(['ping', '--json', '{'])
        self.assertEqual(proc.returncode, 2)
        self.assertIn('JSON', proc.stderr)

    def test_java_bridge_self_test(self):
        proc = subprocess.run(['java', '-cp', str(JAR), 'DbCliTest'],
                              capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        self.assertIn('self-test OK', proc.stdout)


class TestConnectionResolution(unittest.TestCase):
    def test_commands_require_connection_info(self):
        cases = {
            'ping': {},
            'query': {'sql': 'select 1'},
            'execute': {'sql': 'select 1'},
            'list-tables': {},
            'describe-table': {'table': 't'},
            'list-schemas': {},
        }
        for command, payload in cases.items():
            with self.subTest(command=command):
                proc, _ = run_json(command, payload)
                self.assertEqual(proc.returncode, 2)
                self.assertIn('缺少连接信息', proc.stderr)


class TestConnectionFile(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='db-conf-')
        self.file = Path(self.dir) / 'connections.json'

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_add_list_remove(self):
        proc, data = run_json('list-connections', {}, self.file)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(data, [])

        proc, data = run_json('add-connection', {
            'name': 'dev', 'host': '127.0.0.1', 'port': 3306, 'database': 'app', 'user': 'u',
        }, self.file)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(data['ok'])
        self.assertEqual(data['path'], str(self.file))

        saved = json.loads(self.file.read_text(encoding='utf-8'))
        self.assertEqual(saved['dev']['host'], '127.0.0.1')
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)

        proc, data = run_json('list-connections', {}, self.file)
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]['name'], 'dev')
        self.assertEqual(data[0]['source'], 'file')

        proc, data = run_json('remove-connection', {'name': 'dev'}, self.file)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(data['removed'])
        self.assertEqual(json.loads(self.file.read_text(encoding='utf-8')), {})

    def test_remove_missing_reports_error(self):
        proc, _ = run_json('remove-connection', {'name': 'nope'}, self.file)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('未移除', proc.stderr)

    def test_add_rejects_xugu_without_database(self):
        proc, _ = run_json('add-connection', {
            'name': 'xg', 'type': 'xugu', 'host': '127.0.0.1',
        }, self.file)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('database', proc.stderr)


SHOT = HERE.parent / 'cli' / 'db_query_shot.py'


def run_shot(args):
    return subprocess.run([sys.executable, str(SHOT), *args], capture_output=True,
                          text=True, encoding='utf-8')


class TestQueryShot(unittest.TestCase):
    def test_render_writes_html(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / 'q.html'
            proc = run_shot(['render', '--json', json.dumps({
                'tab': 't @db (127.0.0.1:3306)',
                'columns': ['a'],
                'rows': [[1]],
                'mark': 0,
                'out': str(out),
            }, ensure_ascii=False)])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)
            self.assertTrue(data['ok'])
            html = out.read_text(encoding='utf-8')
            self.assertIn('id="mark"', html)
            self.assertIn('t @db', html)

    def test_missing_param_is_usage_error(self):
        proc = run_shot(['render', '--json', '{}'])
        self.assertEqual(proc.returncode, 2)
        self.assertIn('缺少参数', proc.stderr)

    def test_list_and_schema(self):
        proc = run_shot(['list'])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual([item['name'] for item in json.loads(proc.stdout)], ['render'])
        proc = run_shot(['schema', 'render'])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)['required'], ['tab', 'columns', 'rows', 'out'])


if __name__ == '__main__':
    unittest.main()
