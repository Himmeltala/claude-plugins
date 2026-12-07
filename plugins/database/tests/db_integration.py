# @Author: Himmeltala
# @Date: 2026-12-02 13:21:13
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:52:41
# @FilePath: \plugins\database\tests\db_integration.py
# @Description: 数据库 CLI 集成测试，覆盖 MySQL 与虚谷真实连接。
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CLI = HERE.parent / 'cli' / 'db.py'

HOST = os.environ.get('DB_TEST_HOST')
if not HOST:
    print('skip: 设置 DB_TEST_HOST、DB_TEST_USER 等环境变量后运行')
    sys.exit(0)

DB_TYPE = os.environ.get('DB_TEST_TYPE') or 'mysql'
PORT = int(os.environ.get('DB_TEST_PORT') or (5138 if DB_TYPE == 'xugu' else 3306))
CONNECTION = {
    'type': DB_TYPE,
    'host': HOST,
    'port': PORT,
    'database': os.environ.get('DB_TEST_DATABASE') or '',
    'user': os.environ.get('DB_TEST_USER') or '',
    'password': os.environ.get('DB_TEST_PASSWORD') or '',
}

SELECT_ONE = 'SELECT 1 AS n FROM DUAL' if DB_TYPE == 'xugu' else 'SELECT 1 AS n'
SELECT_THREE = (
    'SELECT 1 AS n FROM DUAL UNION ALL SELECT 2 AS n FROM DUAL UNION ALL SELECT 3 AS n FROM DUAL'
    if DB_TYPE == 'xugu'
    else 'SELECT 1 AS n UNION ALL SELECT 2 AS n UNION ALL SELECT 3 AS n'
)


def invoke(command: str, args: dict) -> subprocess.CompletedProcess:
    env = {**os.environ, 'DB_CONNECTIONS': '', 'DB_CONFIG_FILE': '/nonexistent/db.json'}
    return subprocess.run(
        [sys.executable, str(CLI), command, '--json',
         json.dumps({**CONNECTION, **args}, ensure_ascii=False)],
        capture_output=True, text=True, encoding='utf-8', env=env)


def call(command: str, args: dict) -> dict:
    proc = invoke(command, args)
    if proc.returncode != 0:
        raise RuntimeError(f'{command}: {proc.stderr.strip()}')
    return json.loads(proc.stdout)


def expect_error(command: str, args: dict, pattern: str) -> None:
    proc = invoke(command, args)
    if proc.returncode == 0:
        raise RuntimeError(f'{command} 未按预期报错')
    if pattern not in proc.stderr:
        raise RuntimeError(f'{command} 错误信息不符：{proc.stderr}')


ping = call('ping', {})
if ping.get('ok') is not True:
    raise RuntimeError('ping 未返回 ok')
print(f"ping {ping.get('product', '')} {ping.get('version', '')}".strip())

single = call('query', {'sql': SELECT_ONE})
if len(single['rows']) != 1:
    raise RuntimeError('单行查询结果不符')
if not single.get('writeGuard', {}).get('sqlPrecheck'):
    raise RuntimeError('缺少 writeGuard.sqlPrecheck')
if not isinstance(single['writeGuard'].get('driverReadOnly'), bool):
    raise RuntimeError('缺少 writeGuard.driverReadOnly')

limited = call('query', {'sql': SELECT_THREE, 'maxRows': 1})
if limited['rowCount'] != 1:
    raise RuntimeError('maxRows 未生效')
if limited.get('truncated') is not True:
    raise RuntimeError('截断标记未生效')

expect_error('query', {'sql': SELECT_THREE, 'maxRows': 6000}, 'maxRows 上限')
expect_error('describe-table', {}, 'table 不能为空')
expect_error('query', {'sql': 'INSERT INTO no_such_table (id) VALUES (1)'}, '只执行查询语句')
expect_error('query', {'sql': 'DELETE FROM no_such_table'}, '只执行查询语句')
expect_error('execute', {'sql': 'SELECT 1 FROM DUAL; SELECT 2 FROM DUAL'}, '一次只执行一条语句')

schemas = call('list-schemas', {})
if not isinstance(schemas.get('schemas'), list):
    raise RuntimeError('schema 列表格式不符')

print('integration OK')
