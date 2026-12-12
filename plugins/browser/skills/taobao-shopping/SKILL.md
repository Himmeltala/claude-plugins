---
name: taobao-shopping
description: 在淘宝或天猫搜索商品、核对规格尺寸与 SKU 价格、店铺评分和评价数，整理候选清单。用户要求逛淘宝、搜商品、比价、按尺寸/预算筛商品时使用。
---

# 淘宝选购

通用浏览器能力用本插件的 MCP；购物站点专用流程用 `cli/site.mjs`，淘宝适配器在其中。CLI 只读取页面数据，不调用淘宝接口，不绕过风控。

## 前置条件

1. 用 MCP 启动有头浏览器：`browser_launch({ headless: false })`。
2. 用户在窗口里扫码登录。无登录态时商品页会跳登录。
3. 人机验证只能由用户在窗口里完成。CLI 检测到验证会以退出码 3 停止，不要尝试自动拖滑块。

## 调用方式

技能目录上两级是插件根，命令行在 `<插件根>/cli/site.mjs`。

```bash
node <插件根>/cli/site.mjs taobao status
node <插件根>/cli/site.mjs taobao search --json '{"query":"100x40电脑桌 升降","pages":1}'
node <插件根>/cli/site.mjs taobao item --json '{"id":"857750624573","size":{"width":100,"depth":40,"maxWidth":110,"maxDepth":45}}'
```

- 参数用 `--json`、`--args-file <文件>`，或不传时从 stdin 读。
- 成功输出 JSON 到 stdout；`--pretty` 格式化。
- 退出码：0 成功，1 执行错误，2 参数/环境错误，3 需要人机验证，4 登录失效。
- 站点名放在命令前；`site.mjs list` 查看已注册站点。
- `--port` 指定浏览器调试端口，默认读 `BROWSER_PORT`，再默认 9444。

## 命令

| 命令 | 用途 | 主要输出 |
|---|---|---|
| `taobao status` | 检查浏览器连接、当前页、登录与验证状态 | `connected`、`browser`、`url`、`captcha`、`login` |
| `taobao search` | 搜索并抓取结果卡片 | `items[]`：`id`、`title`、`priceFrom`、`reviews` |
| `taobao item` | 打开商品页，读店铺、评分、评价、规格；传 `size` 时读命中 SKU 的准价 | `shop`、`shopScore`、`reviews`、`matchedSize`、`sku.paid`、`sku.list` |

## 使用顺序

1. `status` 确认 `connected: true`、`login: true`、`captcha: false`。
2. `search` 拿候选 id。`priceFrom` 是最低规格起价，不等于目标规格价格。
3. 对候选逐个 `item`，传目标尺寸与上限。尺寸命中后 `sku` 才可信。
4. 按用户口径筛选：尺寸、价格上限、评价数大于 0、店铺评分。缺字段就标注“未验证”，不要猜。
5. 输出清单时同时给商品链接：`https://item.taobao.com/item.htm?id=<id>`。

## 硬性规则

- 不自动破解滑块或选图验证；遇到退出码 3 立即停下，让用户在窗口里操作，再重试当前商品。
- 不并发、不短间隔批量扫详情。`delayMs` 默认 1500；连续访问过多会触发 `RGV587` 风控。
- 不调用淘宝 `mtop` 详情接口做批量抓取；容易限流，且不是页面真实展示价。
- 只读商品元数据与少量评价摘要；不逐条抓评价、不导出全量评论。
- 同店近似重复商品并列保留，不擅自合并或只留一条。

## 参考

- `references/taobao-page.md`：页面数据结构、尺寸与价格口径、风控现象与处理。
