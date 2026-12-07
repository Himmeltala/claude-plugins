#!/usr/bin/env python3
# @Author: Himmeltala
# @Date: 2026-11-27 16:04:07
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 22:01:49
# @FilePath: \plugins\database\cli\db.py
# @Description: 数据库命令行入口，通过 Java JDBC 桥执行 MySQL 与虚谷的查询、DDL、表结构与连接管理。

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN_ROOT = HERE.parent
CLI_JAR = PLUGIN_ROOT / 'tools' / 'DbCli.jar'
DEFAULT_CONFIG_FILE = Path.home() / '.config' / 'claude-database' / 'connections.json'
TIMEOUT_SECONDS = 120

sys.path.insert(0, str(HERE))
from mask import apply_mask  # noqa: E402


def config_file() -> Path:
    return Path(os.environ.get('DB_CONFIG_FILE') or DEFAULT_CONFIG_FILE).expanduser()


def load_connections() -> dict:
    try:
        raw = os.environ.get('DB_CONNECTIONS')
        if raw:
            return json.loads(raw)
        file = config_file()
        if file.exists():
            return json.loads(file.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f'连接配置解析失败：{exc}') from exc
    return {}


def persist_connections(connections: dict) -> Path:
    file = config_file()
    file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = file.parent / f'.connections.{os.getpid()}.tmp'
    temp.write_text(json.dumps(connections, ensure_ascii=False, indent=2), encoding='utf-8')
    os.chmod(temp, 0o600)
    temp.replace(file)
    os.chmod(file, 0o600)
    return file


def find_jars(directory: Path) -> list[Path]:
    out = []
    if not directory.exists():
        return out
    for entry in directory.iterdir():
        if entry.is_dir():
            out.extend(find_jars(entry))
        elif entry.name.endswith('.jar'):
            out.append(entry)
    return out


def version_key(file: Path):
    name = file.name
    stem = name[:-4] if name.endswith('.jar') else name
    parts = []
    for piece in stem.split('.'):
        if piece.isdigit():
            parts.append(int(piece))
    return parts


def driver_classpath() -> list[str]:
    explicit = [p for p in os.environ.get('DB_JDBC_CLASSPATH', '').split(os.pathsep) if p]
    if explicit:
        return explicit
    parts = []
    m2 = Path.home() / '.m2' / 'repository'
    xugu = [p for p in find_jars(m2 / 'com' / 'xugu' / 'xugu-jdbc') if p.name.endswith('.jar')]
    mysql = [
        *[p for p in find_jars(m2 / 'com' / 'mysql' / 'mysql-connector-j') if p.name.endswith('.jar')],
        *[p for p in find_jars(m2 / 'mysql' / 'mysql-connector-java') if p.name.endswith('.jar')],
    ]
    if xugu:
        parts.append(str(max(xugu, key=version_key)))
    if mysql:
        parts.append(str(max(mysql, key=version_key)))
    return parts


def check_environment() -> None:
    if not CLI_JAR.exists():
        raise RuntimeError(f'找不到 JDBC 桥：{CLI_JAR}')
    if not shutil.which('java'):
        raise RuntimeError('需要 java（JDK 8 及以上）')
    if not driver_classpath():
        print('警告：未在 ~/.m2 找到 JDBC 驱动，可用 DB_JDBC_CLASSPATH 指定', file=sys.stderr)


def run_cli(request: dict) -> dict:
    classpath = os.pathsep.join([str(CLI_JAR), *driver_classpath()])
    try:
        proc = subprocess.run(
            ['java', '-cp', classpath, 'DbCli'],
            input=json.dumps(request, ensure_ascii=False),
            capture_output=True,
            text=True,
            encoding='utf-8',
            timeout=TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError('数据库调用超时 120s') from exc
    out = proc.stdout.strip()
    try:
        return json.loads(out)
    except json.JSONDecodeError as exc:
        message = proc.stderr.strip() or out or 'DbCli 无输出'
        raise RuntimeError(message) from exc


def inline_connection(args: dict) -> tuple[dict, str | None]:
    if not args.get('host') and not args.get('url'):
        raise RuntimeError('缺少连接信息：传 connection（已注册名），或直接传 host/port/user/password，或传 url')
    cfg = {k: v for k, v in args.items() if k not in ('connection', 'passwordEnv')}
    return cfg, args.get('passwordEnv')


def call(action: str, args: dict) -> dict:
    if args.get('connection'):
        connections = load_connections()
        if args['connection'] not in connections:
            raise RuntimeError(
                f"连接不存在：{args['connection']}；已注册：{', '.join(connections) or '无'}")
        cfg = dict(connections[args['connection']])
    else:
        cfg, _ = inline_connection(args)
    password_env = args.get('passwordEnv') or cfg.get('passwordEnv')
    payload = {**cfg, **args, 'action': action}
    if password_env:
        value = os.environ.get(password_env)
        if value is None:
            raise RuntimeError(f'环境变量 {password_env} 未设置')
        payload['password'] = value
    for key in ('connection', 'passwordEnv'):
        payload.pop(key, None)
    result = run_cli(payload)
    if not result.get('ok'):
        raise RuntimeError(result.get('error') or '数据库执行失败')
    if action in ('query', 'execute') and not os.environ.get('DB_MASK_OFF'):
        result = apply_mask(result)
    return result


CONN_PROPS = {
    'connection': {'type': 'string', 'description': '已注册连接名；不传则用 host/url 直连'},
    'type': {'type': 'string', 'enum': ['mysql', 'mariadb', 'xugu'],
             'description': '数据库类型，默认 mysql；mariadb 按 mysql 处理'},
    'host': {'type': 'string'},
    'port': {'type': 'number'},
    'database': {'type': 'string'},
    'user': {'type': 'string'},
    'password': {'type': 'string'},
    'passwordEnv': {'type': 'string', 'description': '从该环境变量读密码，避免明文出现在对话里'},
    'url': {'type': 'string', 'description': '完整 JDBC URL，优先于 host/port'},
}
INLINE_PROPS = {k: v for k, v in CONN_PROPS.items() if k != 'connection'}


def cmd_list_connections(args: dict):
    connections = load_connections()
    source = 'env' if os.environ.get('DB_CONNECTIONS') else 'file'
    return [
        {
            'name': name,
            'source': source,
            'type': cfg.get('type', 'mysql'),
            'host': cfg.get('host'),
            'port': cfg.get('port'),
            'database': cfg.get('database'),
        }
        for name, cfg in connections.items()
    ]


def cmd_add_connection(args: dict):
    name = args.get('name')
    if not name:
        raise RuntimeError('缺少 name')
    cfg = {k: v for k, v in args.items() if k != 'name'}
    if not cfg.get('host') and not cfg.get('url'):
        raise RuntimeError('缺少 host 或 url')
    if cfg.get('type') == 'xugu' and not cfg.get('database') and not cfg.get('url'):
        raise RuntimeError('虚谷连接必须给 database（库名），只给 host/port 时驱动会报 E50015')
    file = config_file()
    connections = json.loads(file.read_text(encoding='utf-8')) if file.exists() else {}
    connections[name] = cfg
    persist_connections(connections)
    note = ('密码以明文写入 600 权限配置文件，建议改用 passwordEnv'
            if cfg.get('password') and not cfg.get('passwordEnv') else '已写入配置文件')
    return {'ok': True, 'name': name, 'path': str(file), 'note': note}


def cmd_remove_connection(args: dict):
    name = args.get('name')
    file = config_file()
    connections = json.loads(file.read_text(encoding='utf-8')) if file.exists() else {}
    if name not in connections:
        raise RuntimeError(f'未移除：{name}；配置文件中没有该连接')
    del connections[name]
    persist_connections(connections)
    return {'ok': True, 'name': name, 'removed': True}


COMMANDS = {
    'list-connections': {
        'description': '列出已注册的数据库连接（不返回密码）',
        'schema': {'type': 'object', 'properties': {}},
        'run': cmd_list_connections,
    },
    'add-connection': {
        'description': '注册连接并写入配置文件',
        'schema': {'type': 'object', 'properties': {'name': {'type': 'string'}, **INLINE_PROPS},
                   'required': ['name']},
        'run': cmd_add_connection,
    },
    'remove-connection': {
        'description': '从配置文件删除连接',
        'schema': {'type': 'object', 'properties': {'name': {'type': 'string'}}, 'required': ['name']},
        'run': cmd_remove_connection,
    },
    'ping': {
        'description': '测试数据库连接并返回产品与版本',
        'schema': {'type': 'object', 'properties': CONN_PROPS},
        'run': lambda args: call('ping', args),
    },
    'query': {
        'description': '执行只读查询（SELECT/WITH/SHOW/EXPLAIN 等），写语句在执行前被拦截；'
                       '默认最多 200 行，敏感列按列名脱敏，--raw 取原值',
        'schema': {
            'type': 'object',
            'properties': {
                **CONN_PROPS,
                'sql': {'type': 'string'},
                'params': {'type': 'array'},
                'maxRows': {'type': 'number', 'description': '返回行数上限，默认 200，最大 5000'},
                'maxLobChars': {'type': 'number',
                                'description': '单个 LOB 列返回的最大字符/字节数，默认 100000，超出截断'},
            },
            'required': ['sql'],
        },
        'run': lambda args: call('query', {**args, 'maxRows': args.get('maxRows') or 200}),
    },
    'execute': {
        'description': '执行单条 DDL/DML，返回影响行数；SELECT 仍返回结果集并按列脱敏。'
                       '多语句会被拒绝，--raw 取原值',
        'schema': {
            'type': 'object',
            'properties': {
                **CONN_PROPS,
                'sql': {'type': 'string'},
                'params': {'type': 'array'},
                'maxRows': {'type': 'number', 'description': 'SELECT 结果的返回行数上限，默认 200，最大 5000'},
                'maxLobChars': {'type': 'number',
                                'description': '单个 LOB 列返回的最大字符/字节数，默认 100000，超出截断'},
            },
            'required': ['sql'],
        },
        'run': lambda args: call('execute', args),
    },
    'list-tables': {
        'description': '列出表与视图',
        'schema': {'type': 'object', 'properties': {**CONN_PROPS, 'schema': {'type': 'string'}}},
        'run': lambda args: call('list_tables', args),
    },
    'describe-table': {
        'description': '查看表字段：名称、类型、长度、是否可空、默认值',
        'schema': {
            'type': 'object',
            'properties': {**CONN_PROPS, 'table': {'type': 'string'}, 'schema': {'type': 'string'}},
            'required': ['table'],
        },
        'run': lambda args: call('describe_table', args),
    },
    'list-schemas': {
        'description': '列出 schema',
        'schema': {'type': 'object', 'properties': CONN_PROPS},
        'run': lambda args: call('list_schemas', args),
    },
}


def print_json(data, pretty: bool = False) -> None:
    sys.stdout.write(json.dumps(data, ensure_ascii=False, indent=2 if pretty else None) + '\n')


def read_arguments(json_text, args_file) -> dict:
    if args_file:
        text = Path(args_file).read_text(encoding='utf-8')
    elif json_text is not None:
        text = json_text
    else:
        text = '' if sys.stdin.isatty() else sys.stdin.read()
    text = text.strip()
    if not text:
        return {}
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f'参数 JSON 解析失败：{exc}') from exc
    if not isinstance(value, dict):
        raise RuntimeError('参数必须是 JSON 对象')
    return value


def usage() -> str:
    return '\n'.join([
        '用法：python3 cli/db.py <命令> [--json JSON | --args-file FILE] [--pretty] [--raw]',
        '命令：' + '、'.join(COMMANDS),
        '       list 列出命令，schema <命令> 查看参数',
        '       --raw 关闭结果脱敏；也可设 DB_MASK_OFF=1',
    ])


def main() -> int:
    argv = sys.argv[1:]
    options = {'json': None, 'args_file': None, 'pretty': False, 'raw': False, 'help': False}
    positional = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == '--json':
            i += 1
            options['json'] = argv[i] if i < len(argv) else None
        elif arg == '--args-file':
            i += 1
            options['args_file'] = argv[i] if i < len(argv) else None
        elif arg == '--pretty':
            options['pretty'] = True
        elif arg == '--raw':
            options['raw'] = True
        elif arg in ('--help', '-h'):
            options['help'] = True
        else:
            positional.append(arg)
        i += 1

    if options['raw']:
        os.environ['DB_MASK_OFF'] = '1'

    if positional and positional[0] == 'list':
        print_json([{'name': name, 'description': item['description']}
                    for name, item in COMMANDS.items()], options['pretty'])
        return 0
    if positional and positional[0] == 'schema':
        name = positional[1] if len(positional) > 1 else None
        item = COMMANDS.get(name)
        if item is None:
            raise RuntimeError(f'未知命令：{name}')
        print_json(item['schema'], True)
        return 0
    if options['help'] or not positional:
        print(usage())
        return 0

    name = positional[0]
    item = COMMANDS.get(name)
    if item is None:
        raise RuntimeError(f'未知命令：{name}')
    check_environment()
    args = read_arguments(options['json'], options['args_file'])
    result = item['run'](args)
    print_json(result, options['pretty'])
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except (RuntimeError, OSError, json.JSONDecodeError) as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)
