# Python 注释规范

- 语句级与行内说明用 `#`，一行最多两行。
- 模块、类、函数文档使用三引号 docstring；多行 docstring 首行写摘要，空行后写细节。
- 简单函数的 docstring 按 PEP 257 可写成单行；内容多行时保持多行，不把多行说明挤成一行。
- 字段与属性简短说明用 `#`；需要文档说明的类属性可在类 docstring 中说明，不混用块注释。
- 不用 `#` 拼分割线或装饰框。

```python
# 金额单位：万元
amount = 0.0


def load_config(path):
    """读取配置文件。"""
    return {}


def retry_probe(delay_seconds):
    """探测失败后延迟重试。

    失败后等待指定间隔再探测一次。
    """
    pass
```
