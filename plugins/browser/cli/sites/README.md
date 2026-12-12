# 站点描述符

通用浏览器能力在 MCP；单站点的页面结构、登录方式、人机验证和业务操作放在这里。驱动 `cli/site.mjs` 不认识任何站点名或业务词，操作由站点自己声明。

## 新增站点

以 B 站为例：

1. 新建 `sites/bilibili/index.mjs`，导出描述符：
   `{ name, label, operations, createContext }`。
2. 在 `sites/index.mjs` 的 `sites` Map 里加一行 `['bilibili', bilibiliSite]`。
3. 可选：在 `skills/` 下加站点技能，说明可用操作与使用顺序。
4. 页面脚本放 `sites/<name>/page.mjs`；跨站点通用规则放 `domains/`，站点专属规则留在站点目录。
5. 纯解析函数加单元测试；驱动用假站点测试，不依赖真浏览器。

驱动自动提供 `list` 与统一参数/退出码，不用改 `site.mjs`。

## 描述符契约

```js
{
  name: 'bilibili',
  label: '哔哩哔哩',
  operations: {
    status: { description: '连接与登录状态', run: async (args, ctx) => ({ ... }) },
    video:  { description: '读取视频信息', run: async (args, ctx) => ({ ... }) },
    search: { description: '搜索视频',     run: async (args, ctx) => ({ ... }) },
  },
  async createContext({ port, delayMs }) {
    const runtime = createRuntime({ port, delayMs, attachMatch: 'video/' })
    return { runtime, close: () => runtime.close() }
  },
}
```

约定：

- 操作名由站点决定；`status` 建议保留，便于排查连接与登录。
- 操作返回可序列化为 JSON 的对象；失败抛错，不返回空对象伪装成功。
- 参数校验失败用 `SiteError(..., { code: 'args' })`；拦截用 `CaptchaError` / `LoginRequiredError`。
- 上下文资源由 `createContext` 创建，驱动在结束时调用 `close`。

## 共享基础设施

- `lib/runtime.mjs`：连接 MCP 浏览器、节流导航、通用验证/登录检测、`status`。
  - `attachMatch`：优先选中的页签 URL 片段。
  - `captchaTexts`：站点专属验证文案，追加到通用检测。
- `lib/cdp.mjs`：CDP 连接与 `eval`/`navigate`/`waitFor`。
- `lib/errors.mjs`：错误类型，驱动据此返回退出码 3/4。
- `domains/commerce.mjs`：电商站点共享的尺寸、价格、评价规则；视频站点不要依赖。

## 约束

- 不自己启动浏览器；连接 MCP 已启动的调试端口（默认 `BROWSER_PORT` 或 9444）。
- 不封装登录与验证码破解；检测到拦截就抛错，让用户在可见窗口处理。
- 不把站点专有选择器、字段名写进 `lib/` 或驱动。
- 页面脚本失败要显式抛错，不吞异常。
