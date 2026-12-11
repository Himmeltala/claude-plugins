#!/usr/bin/env python3

# @Author: Himmeltala
# @Date: 2026-12-11 13:10:00
# @LastEditors: Himmeltala
# @LastEditTime: 2026-12-11 13:40:00
# @FilePath: \plugins\http-debug\tests\test_http_shot.py
# @Description: 接口证据截图页的渲染、高亮、转义与参数校验测试

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'cli'))
import http_shot  # noqa: E402  # pyright: ignore[reportMissingImports]


class RenderTest(unittest.TestCase):
    def test_status_color(self):
        page = http_shot.render({'url': 'http://x/a', 'status': 500, 'out': '/tmp/a.html'})
        self.assertIn('class="status err"', page)
        page = http_shot.render({'url': 'http://x/a', 'status': 200, 'out': '/tmp/a.html'})
        self.assertIn('class="status ok"', page)

    def test_method_badge(self):
        page = http_shot.render({'url': 'http://x/a', 'method': 'post', 'out': '/tmp/a.html'})
        self.assertIn('class="method post"', page)
        self.assertIn('>POST<', page)

    def test_mark_red_box(self):
        page = http_shot.render({'url': 'http://x/a', 'responseBody': '{}',
                                'mark': 'response', 'out': '/tmp/a.html'})
        self.assertIn('class="panel mark"', page)

    def test_json_highlight(self):
        page = http_shot.render({'url': 'http://x/a', 'responseBody': '{"a":1,"b":true}',
                                'out': '/tmp/a.html'})
        self.assertIn('<span class="k">&quot;a&quot;</span>', page)
        self.assertIn('<span class="n">1</span>', page)
        self.assertIn('<span class="l">true</span>', page)

    def test_html_escape(self):
        page = http_shot.render({'url': 'http://x/<script>', 'responseBody': '<img>',
                                'out': '/tmp/a.html'})
        self.assertNotIn('<script>', page)
        self.assertNotIn('<img>', page)
        self.assertIn('&lt;script&gt;', page)

    def test_headers_table(self):
        page = http_shot.render({'url': 'http://x/a',
                                'requestHeaders': {'Content-Type': 'application/json'},
                                'out': '/tmp/a.html'})
        self.assertIn('<th>Key</th><th>Value</th>', page)
        self.assertIn('Content-Type', page)

    def test_theme_fallback(self):
        page = http_shot.render({'url': 'http://x/a', 'theme': 'blue', 'out': '/tmp/a.html'})
        self.assertIn('data-theme="dark"', page)


class SchemaTest(unittest.TestCase):
    def test_required(self):
        self.assertEqual(http_shot.SCHEMA['required'], ['url', 'out'])

    def test_commands(self):
        self.assertIn('render', http_shot.COMMANDS)


if __name__ == '__main__':
    unittest.main()
