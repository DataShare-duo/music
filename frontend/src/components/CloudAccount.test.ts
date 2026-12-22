import { createPinia } from 'pinia'
import { createApp } from 'vue'
import { expect, it, vi } from 'vitest'
import { usePersonal } from '../stores/personal'
import CloudAccount from './CloudAccount.vue'

it('verifies an emailed code without sending registration response metadata', async () => {
  const email = 'listener@example.com'
  const registrationId = 'a'.repeat(32)
  const code = '047921'
  const recoveryCode = 'b'.repeat(32)
  const request = vi
    .fn<typeof fetch>()
    .mockResolvedValueOnce(
      Response.json({ email, registration_id: registrationId, expires_in: 600 }, { status: 202 }),
    )
    .mockResolvedValueOnce(
      Response.json(
        {
          email,
          access_token: 'test-access',
          refresh_token: 'test-refresh',
          recovery_code: recoveryCode,
        },
        { status: 201 },
      ),
    )
    .mockImplementation(async () => Response.json({ data: { active: true, avatar: '' } }))
  vi.stubGlobal('fetch', request)
  vi.stubGlobal('isSecureContext', true)
  const pinia = createPinia()
  const root = document.createElement('div')
  const app = createApp(CloudAccount).use(pinia)
  const personal = usePersonal(pinia)
  personal.configureCloud()
  app.mount(root)

  function fill(selector: string, value: string) {
    const input = root.querySelector<HTMLInputElement>(selector)!
    input.value = value
    input.dispatchEvent(new Event('input', { bubbles: true }))
  }

  function submit() {
    root.querySelector('form')!.dispatchEvent(new Event('submit', { cancelable: true }))
  }

  try {
    const register = [...root.querySelectorAll('button')].find(
      (button) => button.textContent?.trim() === '邮箱注册',
    )!
    register.click()
    await vi.waitFor(() => expect(root.textContent).toContain('发送验证码'))
    fill('input[type="email"]', email)
    fill('input[type="password"]', 'test passphrase')
    submit()
    await vi.waitFor(() => expect(root.textContent).toContain('验证码已发送到'))

    fill('input[autocomplete="one-time-code"]', code)
    submit()
    await vi.waitFor(() => expect(root.textContent).toContain('退出登录'))

    const [path, options] = request.mock.calls[1]!
    expect(path).toBe('/api/mobile/v1/auth/verify')
    expect(JSON.parse(options!.body as string)).toEqual({
      email,
      registration_id: registrationId,
      code,
    })
    await vi.waitFor(() => expect(personal.busy).toBe(false))
    expect(personal.error).toBe('')
    expect(personal.active).toBe(true)
    expect(root.textContent).toContain(recoveryCode)
  } finally {
    app.unmount()
    sessionStorage.clear()
    vi.unstubAllGlobals()
  }
})
