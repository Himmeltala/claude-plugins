// 生命周期类工具的协议定义。

import { INSTANCE_ID_SCHEMA } from './common.mjs'

export function lifecycleDefinitions(tools) {
  return [
    {
      name: 'browser_launch',
      description: '新建一个隔离的浏览器实例，返回 instanceId；重复调用得到多个互不共享登录态的实例',
      scope: 'global',
      queue: false,
      inputSchema: {
        type: 'object',
        properties: {
          width: { type: 'number' },
          height: { type: 'number' },
          port: { type: 'number' },
          headless: { type: 'boolean', description: '是否无头运行，默认 true；false 需要可用显示（DISPLAY 或 WAYLAND_DISPLAY）。仅首次启动进程时生效，切换模式需先 browser_close({all:true})' },
          storage: { type: 'string', description: '启动后载入的登录态文件路径' },
        },
      },
      run: (_inst, args) => tools.launch(args),
    },
    {
      name: 'browser_close',
      description: '关闭一个实例（传 instanceId）或全部实例（all: true）；关闭实例会立即中止其未完成的调用',
      scope: 'global',
      queue: false,
      inputSchema: {
        type: 'object',
        properties: {
          instanceId: INSTANCE_ID_SCHEMA,
          all: { type: 'boolean', description: '关闭全部实例并结束 Chromium 进程' },
          saveStorage: { type: 'string', description: '关闭前把登录态保存到该文件' },
        },
      },
      run: (_inst, args) => tools.close(args),
    },
    {
      name: 'browser_info',
      description: '查看插件版本、Chromium 与 tesseract 路径及存在性、调试端口、profile 与实例摘要，用于排查连接问题',
      scope: 'global',
      queue: false,
      inputSchema: { type: 'object', properties: {} },
      run: () => tools.info(),
    },
    {
      name: 'browser_image_text',
      description: '用本机 tesseract 识别本地图片文字，返回纯文本；不需要浏览器实例，只出文字，不描述布局与图形',
      scope: 'global',
      queue: false,
      inputSchema: {
        type: 'object',
        properties: {
          path: { type: 'string', description: '本地图片路径' },
          lang: { type: 'string', description: '识别语言，默认 chi_sim+eng' },
          psm: { type: 'number', description: 'tesseract 页面分割模式，透传 --psm' },
        },
        required: ['path'],
      },
      run: (_inst, args) => tools.imageText(args),
    },
  ]
}
