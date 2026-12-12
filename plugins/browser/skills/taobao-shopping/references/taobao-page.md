# 淘宝页面数据与风控

## 页面结构

### 搜索结果页 `s.taobao.com/search`

- 每个商品卡片是 `a[href*="item.htm?id="]`，`a.innerText` 依次包含：标题、卖点、评价摘要、类目、价格、销量、店铺名。
- 卡片价格是“起”价（最低规格），不能当作目标尺寸的价格。
- 登录态失效时仍可能返回卡片，但商品页会跳登录。

### 商品详情页 `item.taobao.com/item.htm`

- 页面内嵌 `window.__ICE_APP_CONTEXT__`，包含 `skuBase`：
  - `skuBase.props[]`：规格维度，尺寸维度名通常为“尺寸”，`values[]` 给出 `name` 与 `vid`。
  - `skuBase.skus[]`：`propPath`（如 `1627207:xxx;148060595:yyy`）到 `skuId` 的映射。
- 店铺头：`[class*="shopHeader--"]`，文本形如“静待花开家居 4.8 90天新增28条好评”。
- 价格：`[class*="normalPrice--"]` 或 `[class*="highlightPrice--"]`，文本形如“平台加补后￥177.5优惠前￥237.5”。
- 评价数：正文“用户评价 · 800+”或卡片“11人评价”。
- 规格按钮 DOM 是 `[class*="valueItem--"]`，选中态类名含 `isSelected`；脚本点击容易与弹层冲突，优先用 URL 参数。

### 指定规格读价

在详情 URL 追加 `&skuId=<skuId>` 会直接选中该规格并显示该规格价格：

```
https://item.taobao.com/item.htm?id=857750624573&skuId=<skuId>
```

这比点击规格按钮稳定，不会触发“AI 筛选”弹层拦截。

## 口径

- `paid`：页面“平台加补后”价格，可能依赖平台补贴资格。
- `list`：页面“优惠前”标价，更接近商品自身定价。预算比较以 `list` 为准，同时保留 `paid`。
- 尺寸字符串形如 `100x40x75cm`、`100x40x0cm`；高度为 0 表示规格名未写高度，不代表没有高度。
- 评价数是页面展示的近似值，`1.2万+` 按 12000 计。

## 风控

现象：

- 详情页标题变为 `CAPTCHA Verification`，正文“Please drag the slider to verify”。
- 页面内弹出滑块层；商品页 HTML 能加载，但价格与规格点击被遮挡。
- 详情接口返回 `RGV587_ERROR::SM::哎哟喂,被挤爆啦`，跳 `punish` 页。

诱因：

- 新设备、新登录、无历史行为。
- 短间隔连续打开商品页或接口。
- 自动化浏览器指纹（无头、Chrome for Testing、网络受限）。
- 直接深链批量访问，没有搜索页起跳。

处理：

1. 用官方 Chrome、有头模式；Playwright 自带的 Chrome for Testing 可能连不上 `cf.aliyun.com`，导致滑块组件加载失败。
2. 让用户在窗口里完成一次滑块，之后一段时间内页面可正常访问。
3. 降低频率：`delayMs` ≥1500，连续失败就停，不要重试轰炸。
4. 退出码 3 时停止本轮，记录已完成结果；等验证完成或风控降温再继续。
5. 不要用脚本模拟滑块轨迹。

## 已知限制

- 未登录无法读详情，CLI 以退出码 4 报错。
- 部分商品没有内嵌 `skuBase`，此时 `sizes` 为空，需要人工看页面。
- 登录态与验证凭证随浏览器进程生命周期失效；重启 `browser_launch` 后要重新登录。
