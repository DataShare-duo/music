import { createPinia } from 'pinia'
import { createApp } from 'vue'
import { expect, it, vi } from 'vitest'
import { logoutStorageKey, usePersonal } from '../stores/personal'
import CloudAccount from './CloudAccount.vue'

it('verifies an emailed code without sending registration response metadata', async () => {
  const email = 'listener@example.com'
  const registrationId = 'a'.repeat(32)
  const code = '047921'
  const recoveryCode = 'b'.repeat(32)
  const request = vi
    .fn<typeof fetch>()
    .mockResolvedValueOnce(Response.json({ email: null }))
    .mockResolvedValueOnce(
      Response.json({ email, registration_id: registrationId, expires_in: 600 }, { status: 202 }),
    )
    .mockResolvedValueOnce(
      Response.json(
        {
          email,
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
  await personal.load()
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

    const [path, options] = request.mock.calls[2]!
    expect(path).toBe('/api/account/auth/verify')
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

it('restores after a temporary network failure and finishes an offline logout after reopening', async () => {
  const email = 'listener@example.com'
  const profile = { data: { active: true, avatar: '' } }
  const request = vi.fn<typeof fetch>()
    .mockRejectedValueOnce(new TypeError('offline'))
    .mockResolvedValueOnce(Response.json({ email }))
    .mockResolvedValueOnce(Response.json(profile))
    .mockResolvedValueOnce(Response.json(profile))
    .mockRejectedValueOnce(new TypeError('offline'))
    .mockResolvedValueOnce(Response.json({ ok: true }))
  vi.stubGlobal('fetch', request)
  try {
    const first = usePersonal(createPinia())
    first.configureCloud()
    await first.load()
    expect(first.accountStatus).toBe('unavailable')
    await first.load()
    expect(first.email).toBe(email)
    expect(first.active).toBe(true)
    expect(sessionStorage.getItem('listen.session')).toBeNull()

    await first.logout()
    expect(first.email).toBe('')
    expect(first.active).toBe(false)
    expect(localStorage.getItem(logoutStorageKey)).toBe('1')

    const reopened = usePersonal(createPinia())
    reopened.configureCloud()
    expect(reopened.logoutPending).toBe(true)
    await reopened.load()
    expect(request.mock.lastCall?.[0]).toBe('/api/account/auth/logout')
    expect(reopened.email).toBe('')
    expect(reopened.accountStatus).toBe('ready')
    expect(localStorage.getItem(logoutStorageKey)).toBeNull()
  } finally {
    localStorage.removeItem(logoutStorageKey)
    vi.unstubAllGlobals()
  }
})
