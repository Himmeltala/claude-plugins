# @Author: Himmeltala
# @Date: 2026-12-07 22:03:21
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-08 11:05:00
# @FilePath: \plugins\database\cli\mask.py
# @Description: 查询结果按列脱敏：密钥整列遮蔽，姓名、编号、手机、证件、地址、网络与密钥类值保留部分

"""查询结果脱敏。

按列名判断敏感类型，只遮值不遮列名；列名认不出时仍会遮字符串里的格式敏感值。
dict/list 单元格逐层下钻，内层按自己的键名再判定。
需要原值时由入口加 --raw 或设 DB_MASK_OFF=1。
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class PatternRule:
    """值级规则：命中后遮住 pattern 的第 group 组，0 表示整段。"""

    label: str
    pattern: re.Pattern
    group: int = 0


# 规则从上到下依次执行，靠后的规则看到的是已遮过的文本。
VALUE_RULES = (
    PatternRule('密钥键值对', re.compile(
        r'(?i)(\b["\']?(?:password|passwd|pwd|passphrase|secret|token|api[_-]?key|'
        r'access[_-]?key|access[_-]?token|secret[_-]?key|private[_-]?key|'
        r'client[_-]?secret|auth(?:entication)?[_-]?token|credentials?|'
        r'authorization|cookie|session[_-]?id|csrf[_-]?token|xsrf[_-]?token|csrf|'
        r'xsrf|signature|salt)["\']?\s*[:=]\s*["\']?)'
        r'([^\s"\',;(){}\[\]]{3,})(?=["\',;\s)}\]]|$)'), 2),
    PatternRule('连接串密码', re.compile(
        r'([A-Za-z][A-Za-z0-9+.-]*://[^/\s:@]+:)([^@\s/]{1,})@'), 2),
    PatternRule('认证头', re.compile(
        r'(?i)\b(Bearer|Basic|Token)\s+([A-Za-z0-9._~+/=-]{8,})'), 2),
    PatternRule('JWT', re.compile(
        r'\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}')),
    PatternRule('云令牌', re.compile(
        r'(?:AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{20,}|xox[abpsr]-[A-Za-z0-9-]{10,}|'
        r'sk-[A-Za-z0-9]{20,})')),
    PatternRule('十六进制密钥', re.compile(
        r'(?i)(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])')),
    PatternRule('十六进制密钥', re.compile(
        r'(?i)(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])')),
    PatternRule('身份证号', re.compile(
        r'(?<!\d)(\d{6}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx])'
        r'(?!\d)'), 1),
    PatternRule('身份证号', re.compile(
        r'(?<!\d)(\d{6}\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3})(?!\d)'), 1),
    PatternRule('手机号', re.compile(
        r'(?<!\d)((?:\+|00)?86[\s-]?)?(1[3-9]\d(?:[\s-]?\d){8})(?!\d)'), 2),
    PatternRule('银行卡号', re.compile(
        r'(?<!\d)((?:62|4|5[1-5])(?:[\s-]?\d){13,17})(?!\d)'), 1),
    PatternRule('IP地址', re.compile(
        r'(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])')),
    PatternRule('MAC地址', re.compile(
        r'(?i)(?<![0-9a-f:.-])(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}(?![0-9a-f:.-])')),
    PatternRule('车牌号', re.compile(
        r'[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼使领]'
        r'[A-Z][A-Z0-9]{5,6}')),
)

PEM_RE = re.compile(
    r'(-----BEGIN [A-Z ]*PRIVATE KEY-----)(.*?)(-----END [A-Z ]*PRIVATE KEY-----)',
    re.S)

PLACEHOLDERS = ('$', '<', '{{', '%', 'null', 'none', 'true', 'false', 'undefined')


@dataclass(frozen=True)
class ColumnRule:
    """列名规则：关键词按子串命中，短词按整段命中，先命中先得。"""

    kind: str
    keywords: tuple = ()
    words: frozenset = frozenset()

    def matches(self, joined, parts):
        return any(k in joined for k in self.keywords) or bool(set(parts) & self.words)


# 顺序即优先级：泛化关键词（name/code）必须排在具体类型之后。
COLUMN_RULES = (
    ColumnRule('secret', (
        'password', 'passwd', 'passphrase', 'secret', 'token', 'cookie', 'session',
        'signature', 'salt', 'credential', 'authorization', 'apikey', 'privatekey',
        'accesskey', 'secretkey', 'clientsecret', 'csrf', 'xsrf', 'jwt',
    ), frozenset({'pwd', 'pass'})),
    ColumnRule('phone', ('phone', 'mobile', 'telephone', 'cellphone', 'fax', '手机', '电话'),
               frozenset({'tel', 'cell'})),
    ColumnRule('email', ('email', 'mail', '邮箱')),
    ColumnRule('idcard', ('idcard', 'idno', 'idnumber', 'idcode', 'certno', 'identity',
                          'certificate', '身份证', '证件号', '证件')),
    ColumnRule('docno', ('passport', 'license', 'licence', 'plate', 'ssn', '护照',
                         '车牌', '驾照', '驾驶证', '社保')),
    ColumnRule('address', ('address', 'addr', '住址', '地址')),
    ColumnRule('name', ('name', '姓名', '名称', '联系人', '用户名', '昵称',
                        'realname', '公司', '单位', '部门')),
    ColumnRule('bank', ('bank', 'card', 'account', '银行卡', '卡号', '账户')),
    ColumnRule('code', ('code', 'serial', 'number', '编号', '编码', '代码', '单号',
                        '工号', '学号', '流水号', '区划', '房间', 'room'),
               frozenset({'no', 'num', 'sn', 'seq'})),
)

EMAIL_RE = re.compile(r'([A-Za-z0-9._%+-]+)(@[A-Za-z0-9.-]+\.[A-Za-z]{2,})')


def is_placeholder(value):
    low = value.strip().lower()
    return not low or low.startswith(PLACEHOLDERS) or set(low) <= {'*', 'x', '.'}


def mask_group(match, group):
    whole = match.group(0)
    base = match.start()
    start, end = match.span(group)
    return whole[:start - base] + '*' * (end - start) + whole[end - base:]


def sub_group(pattern, group, text):
    def repl(match):
        if group and is_placeholder(match.group(group)):
            return match.group(0)
        return mask_group(match, group)
    return pattern.sub(repl, text)


def mask_pem(text):
    def repl(match):
        body = match.group(2)
        return match.group(1) + ''.join(c if c in '\r\n' else '*' for c in body) \
            + match.group(3)
    return PEM_RE.sub(repl, text)


def mask_patterns(text):
    for rule in VALUE_RULES:
        text = sub_group(rule.pattern, rule.group, text)
    text = mask_pem(text)
    return mask_email(text)


def split_label(label):
    label = re.sub(r'([a-z0-9])([A-Z])', r'\1_\2', str(label))
    return [p for p in re.split(r'[^0-9A-Za-z一-鿿]+', label.lower()) if p]


def column_kind(label):
    parts = split_label(label)
    joined = ''.join(parts)
    for rule in COLUMN_RULES:
        if rule.matches(joined, parts):
            return rule.kind
    return None


def mask_email(text):
    def repl(match):
        local, domain = match.group(1), match.group(2)
        if not local or set(local) <= {'*'}:
            return match.group(0)
        return local[0] + '***' + domain
    return EMAIL_RE.sub(repl, text)


def keep_tail(text, keep):
    if len(text) > keep:
        return '*' * (len(text) - keep) + text[-keep:]
    return '*' * max(len(text) - 1, 0) + text[-1:] if text else text


def _mask_secret(text):
    return '******'


def _mask_phone(text):
    return text[:3] + '*' * max(len(text) - 7, 0) + text[-4:] if len(text) >= 8 \
        else '*' * len(text)


def _mask_idcard(text):
    return text[:6] + '*' * max(len(text) - 10, 0) + text[-4:] if len(text) >= 10 \
        else '*' * len(text)


def _mask_email_kind(text):
    masked = mask_email(text)
    if masked == text and '@' not in text:
        masked = text[0] + '***' if text else text
    return masked


def _mask_tail4(text):
    return keep_tail(text, 4)


def _mask_code(text):
    return keep_tail(text, 2)


def _mask_name(text):
    return text[0] + '**' if text else text


def _mask_address(text):
    if len(text) > 6:
        return text[:6] + '***'
    return text[0] + '***' if text else text


def _mask_keep(text):
    return text


MASKERS = {
    'secret': _mask_secret,
    'phone': _mask_phone,
    'idcard': _mask_idcard,
    'email': _mask_email_kind,
    'bank': _mask_tail4,
    'docno': _mask_tail4,
    'code': _mask_code,
    'name': _mask_name,
    'address': _mask_address,
}


def mask_value(value, kind=None):
    if value is None:
        return value
    if isinstance(value, dict):
        return {k: mask_value(v, column_kind(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [mask_value(v, kind) for v in value]
    if kind is None:
        return mask_patterns(value) if isinstance(value, str) else value
    text = value if isinstance(value, str) else str(value)
    return mask_patterns(MASKERS.get(kind, _mask_keep)(text))


def apply_mask(result):
    """就地改写 rows，返回附加 maskedColumns 与 maskNote 的结果。"""
    columns = result.get('columns')
    rows = result.get('rows')
    if not isinstance(columns, list) or not isinstance(rows, list):
        return result
    kinds = [column_kind(col) for col in columns]
    changed = set()
    for row in rows:
        if not isinstance(row, list):
            continue
        for i in range(min(len(row), len(columns))):
            value = row[i]
            if value is None:
                continue
            masked = mask_value(value, kinds[i])
            if masked is not value and masked != value:
                row[i] = masked
                changed.add(i)
            elif kinds[i]:
                changed.add(i)
    labels = [columns[i] for i in sorted(changed)]
    if labels:
        result['maskedColumns'] = labels
        result['maskNote'] = '敏感列已脱敏；需要原值请加 --raw 重新查询'
    return result
