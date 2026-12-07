#!/usr/bin/env python3

# @Author: Himmeltala
# @Date: 2026-12-07 22:01:25
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 22:05:23
# @FilePath: \plugins\database\tests\test_mask.py
# @Description: 查询结果脱敏的列名判定与取值遮盖测试

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'cli'))
import mask  # noqa: E402  # pyright: ignore[reportMissingImports]


class ColumnKindTest(unittest.TestCase):
    def test_secret_columns(self):
        for label in ('password', 'user_password', 'accessToken', 'client_secret',
                      'authorization', 'cookie', 'session_id', 'api_key'):
            with self.subTest(label=label):
                self.assertEqual(mask.column_kind(label), 'secret')

    def test_loose_match(self):
        self.assertEqual(mask.column_kind('token_count'), 'secret')
        self.assertEqual(mask.column_kind('status_code'), 'code')
        self.assertEqual(mask.column_kind('postal_code'), 'code')
        self.assertEqual(mask.column_kind('table_name'), 'name')
        self.assertEqual(mask.column_kind('product_name'), 'name')

    def test_pii_columns(self):
        cases = {
            'phone': 'phone', 'mobile_no': 'phone', 'userPhone': 'phone',
            '手机号': 'phone', '联系电话': 'phone',
            'email': 'email', 'email_addr': 'email', '邮箱': 'email',
            'id_card': 'idcard', 'idcard_no': 'idcard', 'id_no': 'idcard',
            '身份证号': 'idcard', 'cert_no': 'idcard',
            'bank_card_no': 'bank', '银行卡号': 'bank', 'account_no': 'bank',
            'passport_no': 'docno', '护照号': 'docno', 'plate_no': 'docno',
            'address': 'address', '住址': 'address', '收货地址': 'address',
        }
        for label, kind in cases.items():
            with self.subTest(label=label):
                self.assertEqual(mask.column_kind(label), kind)

    def test_name_columns(self):
        for label in ('name', 'user_name', 'userName', 'full_name', 'nickname',
                      '联系人', '姓名', '用户名称'):
            with self.subTest(label=label):
                self.assertEqual(mask.column_kind(label), 'name')

    def test_code_columns(self):
        for label in ('code', 'order_no', 'orderNo', 'serial_no', 'sn',
                      '编号', '编码', '工号', '流水号'):
            with self.subTest(label=label):
                self.assertEqual(mask.column_kind(label), 'code')

    def test_unrelated_columns_untouched(self):
        for label in ('id', 'create_time', 'amount', 'remark', 'version'):
            with self.subTest(label=label):
                self.assertIsNone(mask.column_kind(label))


class MaskValueTest(unittest.TestCase):
    def test_phone_keeps_head_and_tail(self):
        self.assertEqual(mask.mask_value('13812345678', 'phone'), '138****5678')

    def test_idcard_keeps_head_and_tail(self):
        self.assertEqual(mask.mask_value('110101199003071234', 'idcard'),
                         '110101********1234')

    def test_email_keeps_domain(self):
        self.assertEqual(mask.mask_value('zhang.san@example.com', 'email'),
                         'z***@example.com')

    def test_bank_keeps_tail(self):
        self.assertEqual(mask.mask_value('6222021234567890123', 'bank'),
                         '***************0123')

    def test_secret_replaced(self):
        self.assertEqual(mask.mask_value('TopSecret', 'secret'), '******')

    def test_none_kept(self):
        self.assertIsNone(mask.mask_value(None, 'phone'))

    def test_plain_number_kept(self):
        self.assertEqual(mask.mask_value(42, None), 42)

    def test_email_inside_text_masked(self):
        self.assertEqual(mask.mask_value('联系 zhang@example.com', None),
                         '联系 z***@example.com')

    def test_value_scan_any_column(self):
        text = ('备注 13812345678 身份证 110101199003071234 '
                'mysql://root:Pa55w0rd@10.0.0.9/db token=abc123def')
        masked = mask.mask_value(text, None)
        for secret in ('13812345678', '110101199003071234', 'Pa55w0rd', 'abc123def'):
            self.assertNotIn(secret, masked)

    def test_value_scan_jwt_and_bank(self):
        masked = mask.mask_value(
            'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.c2lnbmF0dXJl '
            '卡号 6222021234567890123', None)
        self.assertNotIn('eyJhbGciOiJIUzI1NiJ9', masked)
        self.assertNotIn('6222021234567890123', masked)

    def test_plain_text_kept(self):
        for text in ('hello world', '2026-12-07 10:00:00', '状态：已完成'):
            with self.subTest(text=text):
                self.assertEqual(mask.mask_value(text, None), text)

    def test_placeholder_kept(self):
        self.assertEqual(mask.mask_value('password=${DB_PASSWORD}', None),
                         'password=${DB_PASSWORD}')


class ApplyMaskTest(unittest.TestCase):
    def test_result_rows_masked(self):
        result = {
            'ok': True,
            'columns': ['id', 'password', 'phone', 'amount', 'email'],
            'rows': [
                [1, 'TopSecret', '13812345678', 7, 'zhang@example.com'],
                [2, None, '13900001111', 8, 'li@example.com'],
            ],
        }
        mask.apply_mask(result)
        self.assertEqual(result['rows'][0][0], 1)
        self.assertEqual(result['rows'][0][1], '******')
        self.assertEqual(result['rows'][0][2], '138****5678')
        self.assertEqual(result['rows'][0][3], 7)
        self.assertEqual(result['rows'][0][4], 'z***@example.com')
        self.assertIsNone(result['rows'][1][1])
        self.assertIn('password', result['maskedColumns'])
        self.assertIn('maskNote', result)

    def test_non_result_payload_untouched(self):
        result = {'ok': True, 'tables': [{'name': 't_user'}]}
        self.assertEqual(mask.apply_mask(result), result)


if __name__ == '__main__':
    unittest.main()
