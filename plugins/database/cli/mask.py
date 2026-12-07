# @Author: Himmeltala
# @Date: 2026-12-07 22:03:21
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-07 22:05:23
# @FilePath: \plugins\database\cli\mask.py
# @Description: 查询结果按列脱敏：密钥整列遮蔽，姓名、编号、手机、证件、地址保留部分

"""查询结果脱敏。

按列名判断敏感类型，只遮值不遮列名；列名认不出时仍会遮字符串里的邮箱。
需要原值时由入口加 --raw 或设 DB_MASK_OFF=1。
"""

import re

# 命中宽松：列名包含关键词即算，关键词短的按整段匹配，避免 hotel 里的 tel 之类误伤。
SECRET_TEXT = (
    'password', 'passwd', 'passphrase', 'secret', 'token', 'cookie', 'session',
    'signature', 'salt', 'credential', 'authorization', 'apikey', 'privatekey',
    'accesskey', 'secretkey', 'clientsecret', 'csrf', 'xsrf', 'jwt',
)
SECRET_WORDS = {'pwd', 'pass'}

PHONE_TEXT = ('phone', 'mobile', 'telephone', 'cellphone', 'fax', '手机', '电话')
PHONE_WORDS = {'tel', 'cell'}

EMAIL_TEXT = ('email', 'mail', '邮箱')
ID_TEXT = ('idcard', 'idno', 'idnumber', 'idcode', 'certno', 'identity',
           'certificate', '身份证', '证件号', '证件')
BANK_TEXT = ('bank', 'card', 'account', '银行卡', '卡号', '账户')
ADDRESS_TEXT = ('address', 'addr', '住址', '地址')
DOCNO_TEXT = ('passport', 'license', 'licence', 'plate', 'ssn', '护照',
              '车牌', '驾照', '驾驶证', '社保')
NAME_TEXT = ('name', '姓名', '名称', '联系人', '用户名', '昵称')
CODE_TEXT = ('code', 'serial', 'number', '编号', '编码', '代码', '单号',
             '工号', '学号', '流水号')
CODE_WORDS = {'no', 'num', 'sn', 'seq'}

EMAIL_RE = re.compile(r'([A-Za-z0-9._%+-]+)(@[A-Za-z0-9.-]+\.[A-Za-z]{2,})')

# 值级扫描：不看列名，任何单元格命中都遮，规则与 sensitive-guard 一致。
VALUE_RULES = [
    (re.compile(
        r'(?i)(\b["\']?(?:password|passwd|pwd|passphrase|secret|token|api[_-]?key|'
        r'access[_-]?key|access[_-]?token|secret[_-]?key|private[_-]?key|'
        r'client[_-]?secret|auth(?:entication)?[_-]?token|credentials?|'
        r'authorization|cookie|session[_-]?id|csrf[_-]?token|xsrf[_-]?token|csrf|'
        r'xsrf|signature|salt)["\']?\s*[:=]\s*["\']?)'
        r'([^\s"\',;(){}\[\]]{3,})(?=["\',;\s)}\]]|$)'), 2),
    (re.compile(r'([A-Za-z][A-Za-z0-9+.-]*://[^/\s:@]+:)([^@\s/]{1,})@'), 2),
    (re.compile(r'(?i)\b(Bearer|Basic|Token)\s+([A-Za-z0-9._~+/=-]{8,})'), 2),
    (re.compile(r'\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}'), 0),
    (re.compile(r'(?:AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{20,}|xox[abpsr]-[A-Za-z0-9-]{10,}|'
                r'sk-[A-Za-z0-9]{20,})'), 0),
    (re.compile(r'(?<!\d)(\d{6}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}'
                r'[\dXx])(?!\d)'), 1),
    (re.compile(r'(?<!\d)(1[3-9]\d{9})(?!\d)'), 1),
    (re.compile(r'(?<!\d)(62\d{14,17}|4\d{15,18}|5[1-5]\d{14,17})(?!\d)'), 1),
    (re.compile(r'[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼使领]'
                r'[A-Z][A-Z0-9]{5,6}'), 0),
]

PEM_RE = re.compile(
    r'(-----BEGIN [A-Z ]*PRIVATE KEY-----)(.*?)(-----END [A-Z ]*PRIVATE KEY-----)',
    re.S)

PLACEHOLDERS = ('$', '<', '{{', '%', 'null', 'none', 'true', 'false', 'undefined')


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
    for pattern, group in VALUE_RULES:
        text = sub_group(pattern, group, text)
    text = mask_pem(text)
    return mask_email(text)


def split_label(label):
    label = re.sub(r'([a-z0-9])([A-Z])', r'\1_\2', str(label))
    return [p for p in re.split(r'[^0-9A-Za-z一-鿿]+', label.lower()) if p]


def hits(joined, parts, keywords, words=()):
    return any(k in joined for k in keywords) or bool(set(parts) & set(words))


def column_kind(label):
    parts = split_label(label)
    joined = ''.join(parts)
    if hits(joined, parts, SECRET_TEXT, SECRET_WORDS):
        return 'secret'
    if hits(joined, parts, PHONE_TEXT, PHONE_WORDS):
        return 'phone'
    if hits(joined, parts, EMAIL_TEXT):
        return 'email'
    if (hits(joined, parts, ID_TEXT)
            or {'id', 'card'} <= set(parts)
            or ('id' in parts and {'no', 'num', 'number', 'code'} & set(parts))):
        return 'idcard'
    if hits(joined, parts, DOCNO_TEXT):
        return 'docno'
    if hits(joined, parts, ADDRESS_TEXT):
        return 'address'
    if hits(joined, parts, NAME_TEXT):
        return 'name'
    if hits(joined, parts, BANK_TEXT):
        return 'bank'
    if hits(joined, parts, CODE_TEXT, CODE_WORDS):
        return 'code'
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


def mask_value(value, kind):
    if value is None:
        return value
    if kind is None:
        if isinstance(value, str):
            return mask_patterns(value)
        return value
    text = value if isinstance(value, str) else str(value)
    if kind == 'secret':
        return '******'
    if kind == 'phone':
        masked = text[:3] + '*' * max(len(text) - 7, 0) + text[-4:] if len(text) >= 8 \
            else '*' * len(text)
    elif kind == 'idcard':
        masked = text[:6] + '*' * max(len(text) - 10, 0) + text[-4:] if len(text) >= 10 \
            else '*' * len(text)
    elif kind == 'email':
        masked = mask_email(text)
        if masked == text and '@' not in text:
            masked = text[0] + '***' if text else text
    elif kind in ('bank', 'docno'):
        masked = keep_tail(text, 4)
    elif kind == 'code':
        masked = keep_tail(text, 4)
    elif kind == 'name':
        masked = text[0] + '**' if text else text
    elif kind == 'address':
        masked = text[:6] + '***' if len(text) > 6 else text[0] + '***' if text else text
    else:
        masked = text
    return mask_patterns(masked)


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
