#!/usr/bin/env python3

# @Author: Himmeltala
# @Date: 2026-12-07 21:58:19
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 22:04:06
# @FilePath: \plugins\sensitive-guard\tests\test_guard.py
# @Description: 敏感信息护栏的脱敏规则与钩子输出测试

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / 'hooks' / 'scripts' / 'guard.py'
spec = importlib.util.spec_from_file_location('guard', SCRIPT)
assert spec and spec.loader
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)


class MaskTextTest(unittest.TestCase):
    def test_password_value_masked(self):
        text = 'db.password = "S3cretP@ss"\n'
        masked, labels = guard.mask_text(text)
        self.assertIn('密码或令牌', labels)
        self.assertNotIn('S3cretP@ss', masked)
        self.assertEqual(len(masked), len(text))
        self.assertIn('password', masked)

    def test_url_password_masked(self):
        text = 'jdbc:mysql://root:Pa55w0rd@11.1.1.5:3306/db'
        masked, labels = guard.mask_text(text)
        self.assertIn('连接串密码', labels)
        self.assertNotIn('Pa55w0rd', masked)
        self.assertIn('root', masked)

    def test_jwt_masked(self):
        token = 'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJl'
        masked, labels = guard.mask_text('Authorization: ' + token)
        self.assertTrue(labels)
        self.assertNotIn(token, masked)

    def test_more_secret_keys_masked(self):
        for line in ('session_id: 9f8e7d6c5b4a',
                     'cookie = "sid=abc123456789"',
                     'signature: 0a1b2c3d4e5f',
                     'csrf_token = "x9y8z7w6v5"'):
            with self.subTest(line=line):
                masked, labels = guard.mask_text(line)
                self.assertTrue(labels)
                self.assertNotIn('9f8e7d6c5b4a', masked)
                self.assertNotIn('abc123456789', masked)
                self.assertNotIn('0a1b2c3d4e5f', masked)

    def test_bank_card_and_plate_masked(self):
        masked, labels = guard.mask_text('卡号 6222021234567890123 车牌 京A12345')
        self.assertIn('银行卡号', labels)
        self.assertIn('车牌号', labels)
        self.assertNotIn('6222021234567890123', masked)
        self.assertNotIn('京A12345', masked)

    def test_pii_masked(self):
        text = 'tel 13812345678 id 110101199003071234 mail zhang.san@example.com'
        masked, labels = guard.mask_text(text)
        for label in ('手机号', '身份证号', '邮箱'):
            self.assertIn(label, labels)
        self.assertNotIn('13812345678', masked)
        self.assertNotIn('110101199003071234', masked)
        self.assertNotIn('zhang.san@', masked)
        self.assertIn('@example.com', masked)

    def test_private_key_body_masked(self):
        text = ('-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA\n'
                '-----END RSA PRIVATE KEY-----\n')
        masked, labels = guard.mask_text(text)
        self.assertIn('私钥', labels)
        self.assertNotIn('MIIEowIBAAKCAQEA', masked)
        self.assertEqual(text.count('\n'), masked.count('\n'))

    def test_placeholder_kept(self):
        text = 'password: ${DB_PASSWORD}\n'
        masked, labels = guard.mask_text(text)
        self.assertEqual(masked, text)
        self.assertEqual(labels, [])

    def test_clean_text_untouched(self):
        text = 'def add(a, b):\n    return a + b\n'
        masked, labels = guard.mask_text(text)
        self.assertEqual(masked, text)
        self.assertEqual(labels, [])


def run_hook(payload):
    proc = subprocess.run(
        [sys.executable, '-I', str(SCRIPT)],
        input=json.dumps(payload), capture_output=True, text=True,
    )
    return proc.returncode, proc.stdout


class HookTest(unittest.TestCase):
    def test_read_redirected_to_sanitized_copy(self):
        with tempfile.NamedTemporaryFile('w', suffix='.properties', delete=False) as fh:
            fh.write('password=TopSecret123\nhost=11.1.1.5\n')
            path = fh.name
        try:
            code, out = run_hook({
                'hook_event_name': 'PreToolUse',
                'tool_name': 'Read',
                'tool_input': {'file_path': path, 'offset': 0, 'limit': 50},
            })
            self.assertEqual(code, 0)
            data = json.loads(out)
            updated = data['hookSpecificOutput']['updatedInput']
            self.assertNotEqual(updated['file_path'], path)
            self.assertEqual(updated['offset'], 0)
            self.assertEqual(updated['limit'], 50)
            content = Path(updated['file_path']).read_text(encoding='utf-8')
            self.assertNotIn('TopSecret123', content)
            self.assertIn('host=11.1.1.5', content)
            self.assertEqual(content.count('\n'),
                             Path(path).read_text(encoding='utf-8').count('\n'))
        finally:
            Path(path).unlink(missing_ok=True)

    def test_clean_file_passes_through(self):
        with tempfile.NamedTemporaryFile('w', suffix='.py', delete=False) as fh:
            fh.write('print("hello")\n')
            path = fh.name
        try:
            code, out = run_hook({
                'hook_event_name': 'PreToolUse',
                'tool_name': 'Read',
                'tool_input': {'file_path': path},
            })
            self.assertEqual(code, 0)
            self.assertEqual(out.strip(), '')
        finally:
            Path(path).unlink(missing_ok=True)

    def test_prompt_guard_warns_without_echoing_secret(self):
        code, out = run_hook({
            'hook_event_name': 'UserPromptSubmit',
            'prompt': '连接 mysql://root:Hunter2Pass@10.0.0.1 报错',
        })
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertNotIn('Hunter2Pass', out)
        self.assertIn('additionalContext', data['hookSpecificOutput'])
        self.assertIn('systemMessage', data)

    def test_malformed_input_passes(self):
        proc = subprocess.run([sys.executable, '-I', str(SCRIPT)],
                              input='not json', capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout.strip(), '')


if __name__ == '__main__':
    unittest.main()
