// 站点命令的公共错误类型。CLI 只按 code 映射退出码，不关心具体站点。

export class SiteError extends Error {
  constructor(message, { code = 'site' } = {}) {
    super(message)
    this.name = 'SiteError'
    this.code = code
  }
}

export class CaptchaError extends SiteError {
  constructor(message = '站点要求人机验证，请在可见浏览器窗口里完成验证') {
    super(message, { code: 'captcha' })
    this.name = 'CaptchaError'
  }
}

export class LoginRequiredError extends SiteError {
  constructor(message = '登录态无效，请先在浏览器里登录') {
    super(message, { code: 'login' })
    this.name = 'LoginRequiredError'
  }
}
