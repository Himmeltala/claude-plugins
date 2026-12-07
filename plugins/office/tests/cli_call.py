# @Author: Himmeltala
# @Date: 2026-12-04 10:09:41
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:52:41
# @FilePath: \plugins\office\tests\cli_call.py
# @Description: 测试辅助：用 CLI 调用一个工具并回显结果。

# 以 CLI 驱动 cli/office.py：cli_call.py <tool> '<json-args>'
# 把工具返回原文写到 stdout；非零退出表示工具报错。
import json
import os
import subprocess
import sys

CLI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "cli", "office.py")


def main():
    tool = sys.argv[1]
    args = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    proc = subprocess.run(
        [sys.executable, CLI, tool, "--json", json.dumps(args, ensure_ascii=False)],
        capture_output=True,
        text=True,
    )
    sys.stdout.write(proc.stdout)
    if proc.stderr.strip():
        print("---- stderr ----\n" + proc.stderr.strip(), file=sys.stderr)
    sys.exit(proc.returncode)


if __name__ == "__main__":
    main()
