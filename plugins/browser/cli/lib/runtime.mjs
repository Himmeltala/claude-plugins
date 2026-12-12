// 基础设施层：站点之间共用的浏览器会话、节流与通用拦截检测。

import { attachPage, probe, sleep } from './cdp.mjs'
import { CaptchaError, LoginRequiredError } from './errors.mjs'

const BLOCK_STATE = `(() => {
  const title = document.title || '';
  const body = document.body.innerText || '';
  return {
    title,
    url: location.href,
    captcha: /CAPTCHA/i.test(title) || body.includes('Please drag the slider to verify'),
    login: /login\\.|passport\\./.test(location.href) || /密码登录|短信登录/.test(body.slice(0, 500)),
    body: body.slice(0, 2000),
  };
})()`

/**
 * 站点上下文的基础运行时。
 * attachMatch：优先选中的页签 URL 片段；captchaTexts：站点专属验证文案。
 */
export function createRuntime({ port, delayMs = 1500, attachMatch = '', captchaTexts = [] } = {}) {
  let session = null
  let lastNavigationAt = 0

  async function ensure() {
    if (!session) session = await attachPage({ port, match: attachMatch })
    return session
  }

  async function navigate(url) {
    const wait = lastNavigationAt + delayMs - Date.now()
    if (wait > 0) await sleep(wait)
    const s = await ensure()
    await s.navigate(url)
    lastNavigationAt = Date.now()
  }

  async function blockState() {
    const s = await ensure()
    const state = await s.eval(BLOCK_STATE)
    if (captchaTexts.some((t) => (state.body || '').includes(t))) state.captcha = true
    return state
  }

  async function assertNotBlocked() {
    const state = await blockState()
    if (state.captcha) throw new CaptchaError()
    if (state.login) throw new LoginRequiredError()
    return state
  }

  return {
    port,
    delayMs,
    attach: ensure,
    navigate,
    eval: async (expression) => (await ensure()).eval(expression),
    waitFor: async (expression, opts) => (await ensure()).waitFor(expression, opts),
    blockState,
    assertNotBlocked,
    sleep,
    async status() {
      const version = await probe(port)
      if (!version) return { connected: false, port }
      const state = await blockState()
      return {
        connected: true,
        port,
        browser: version.Browser,
        url: state.url,
        title: state.title,
        captcha: state.captcha,
        login: state.login,
      }
    },
    close() {
      session?.close()
      session = null
    },
  }
}
