// 站点注册表：新增站点在此加一行，驱动与文档不需要认识站点细节。

import { taobaoSite } from './taobao/index.mjs'

export const sites = new Map([
  ['taobao', taobaoSite],
])
