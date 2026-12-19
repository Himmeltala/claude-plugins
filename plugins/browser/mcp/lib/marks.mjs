/*
 * @Author: Himmeltala
 * @Date: 2026-12-13 03:57:57
 * @LastEditors: Himmeltala
 * @LastEditTime: 2026-12-19 11:38:19
 * @FilePath: \plugins\browser\mcp\lib\marks.mjs
 * @Description: 截图标注的编号、图例与裁剪框计算
 */

// 截图标注的纯计算：编号、图例与裁剪框。不接触浏览器。

export const symbols = (n) => (n >= 1 && n <= 20) ? String.fromCharCode(0x245F + n) : `[${n}]`

// 给度量结果补编号、符号和显示文字，并生成图例。
export function annotateMarks(raw, numbered) {
  const found = raw.filter((b) => b.found)
  const legend = []
  raw.forEach((b, i) => {
    const no = numbered && b.found ? raw.slice(0, i + 1).filter((x) => x.found).length : 0
    b.no = no
    b.symbol = no ? symbols(no) : ''
    const title = b.label || ''
    if (no) b.display = `${b.symbol} ${title}`.trim()
    else b.display = title
    if (b.found) legend.push(`${b.symbol ? b.symbol + ' ' : ''}${title || `标记 ${i + 1}`}`.trim())
  })
  return { found, legend }
}

// 计算只截标记区域的裁剪框（文档坐标）。
export function planCrop(found, margin) {
  const labelRoom = 42
  const xs = found.map((b) => b.dx - b.pad - margin)
  const ys = found.map((b) => b.dy - b.pad - margin - labelRoom)
  const xe = found.map((b) => b.dx + b.w + b.pad + margin)
  const ye = found.map((b) => b.dy + b.h + b.pad + margin)
  const x = Math.max(0, Math.min(...xs))
  const y = Math.max(0, Math.min(...ys))
  return { x, y, width: Math.max(...xe) - x, height: Math.max(...ye) - y, scale: 1 }
}
