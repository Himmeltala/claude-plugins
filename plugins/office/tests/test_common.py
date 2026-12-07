# @Author: Himmeltala
# @Date: 2026-12-02 13:27:21
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 21:30:57
# @FilePath: \plugins\office\tests\test_common.py
# @Description: 公共工具函数测试。

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import support  # noqa: E402,F401

import common  # noqa: E402


class TestAtomicSave(unittest.TestCase):
    def test_writer_failure_keeps_original(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "a.txt"
            path.write_text("original", encoding="utf-8")

            def fail(temp):
                raise RuntimeError("boom")

            with self.assertRaises(RuntimeError):
                common.atomic_save(path, False, fail)
            self.assertEqual(path.read_text(encoding="utf-8"), "original")
            self.assertEqual(
                [item.name for item in Path(d).iterdir()], ["a.txt"]
            )
