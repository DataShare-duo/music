import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { ApiError, api, post } from '../api'
import { savedSong, songKey, type SavedSong } from '../desktop-songs'

export type MarkKind = 'favorite' | 'like'
export type HistoryKind = 'search' | 'recent'
export interface SongEntry {
  key: string
  song: SavedSong
  at: number
  sourceName?: string
}
interface SearchEntry {
  key: string
  query: string
  at: number
}
interface History<T> {
  epoch: number
  items: T[]
}
interface Profile {
  active: boolean
  avatar: string
  favorite: SongEntry[]
  like: SongEntry[]
  search: History<SearchEntry>
  recent: History<SongEntry>
  conflict?: boolean
}
interface Session {
  email: string | null
  recovery_code?: string
}

export const logoutStorageKey = 'listen.logout.pending'

function storedLogout() {
  try {
    return localStorage.getItem(logoutStorageKey) === '1'
  } catch {
    return false
  }
}

function avatarPayload(file: File) {
  if (
    !file.size ||
    file.size > 2 * 1024 * 1024 ||
    !['image/jpeg', 'image/png', 'image/webp'].includes(file.type)
  )
    throw new Error('请选择不超过 2 MiB 的 JPEG、PNG 或 WebP 图片')
  return new Promise<{ mime: string; base64: string }>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve({ mime: file.type, base64: String(reader.result).split(',')[1]! })
    reader.onerror = () => reject(new Error('无法读取头像文件'))
    reader.readAsDataURL(file)
  })
}

export const usePersonal = defineStore('desktop-personal', () => {
  const profile = ref<Profile>()
  const active = computed(() => profile.value?.active === true)
  const avatar = ref('')
  const error = ref('')
  const busy = ref(false)
  const marksPending = ref(new Set<string>())
  const email = ref('')
  const recoveryCode = ref('')
  const accountStatus = ref<'checking' | 'ready' | 'unavailable'>('checking')
  const logoutPending = ref(false)
  let cloud: 'web' | 'desktop' | undefined
  let desktopKey = ''
  let pending = Promise.resolve()

  function remember(address: string | null) {
    if (email.value === (address || '')) return
    email.value = address || ''
    profile.value = undefined
    avatar.value = ''
    recoveryCode.value = ''
  }

  function configureCloud(local = false) {
    cloud = local ? 'desktop' : 'web'
    desktopKey = local ? new URLSearchParams(location.hash.slice(1)).get('desktop-key') || '' : ''
    syncLogout()
    try {
      sessionStorage.removeItem('listen.session')
    } catch {
      // Browser storage may be disabled.
    }
  }

  function syncLogout(waiting = storedLogout()) {
    if (cloud !== 'web') return
    if (waiting) {
      logoutPending.value = true
      remember(null)
    } else if (logoutPending.value) {
      logoutPending.value = false
      accountStatus.value = 'ready'
    }
  }

  function setLogoutPending(value: boolean) {
    logoutPending.value = value
    try {
      if (value) localStorage.setItem(logoutStorageKey, '1')
      else localStorage.removeItem(logoutStorageKey)
    } catch {
      // Keep the retry pending in this tab when browser storage is disabled.
    }
  }

  function accountOptions(): RequestInit {
    return {
      headers: desktopKey ? { 'X-Tingjian-Desktop-Key': desktopKey } : {},
      signal: AbortSignal.timeout(25_000),
    }
  }

  const accountPost = <T,>(path: string, data: object) =>
    post<T>('/account/' + path, data, accountOptions())
  const sendCode = (email: string, password: string) =>
    accountPost<{ email: string; registration_id: string }>('auth/register', { email, password })

  function signIn(action: 'login' | 'verify' | 'recover', data: object) {
    return serialize(async () => {
      if (logoutPending.value || (cloud === 'web' && storedLogout())) await finishLogout()
      error.value = ''
      const value = await accountPost<Session>('auth/' + action, data)
      remember(value.email)
      recoveryCode.value = value.recovery_code || ''
      accountStatus.value = 'ready'
      try {
        await loadProfile()
      } catch (problem) {
        error.value = (problem as Error).message
      }
    })
  }

  async function finishLogout() {
    const result = await accountPost<{ revoked?: boolean }>('auth/logout', {})
    remember(null)
    accountStatus.value = 'ready'
    if (cloud === 'web') setLogoutPending(false)
    if (result.revoked === false) error.value = '已退出本机，云端暂时无法撤销本次会话'
  }

  function logout() {
    return enqueue(async () => {
      if (cloud === 'web') {
        setLogoutPending(true)
        remember(null)
      }
      await finishLogout()
    })
  }

  async function call(action: string, data: object = {}) {
    const payload = { action, data }
    let value: Profile
    if (cloud) {
      if (!email.value || logoutPending.value || (cloud === 'web' && storedLogout()))
        throw new Error('请登录个人空间')
      try {
        value = (await accountPost<{ data: Profile }>('personal', { ...payload, email: email.value })).data
      } catch (problem) {
        if (problem instanceof ApiError && ['invalid_session', 'account_changed'].includes(problem.code)) {
          remember(null)
          if (problem.code === 'account_changed') accountStatus.value = 'unavailable'
        }
        throw problem
      }
    } else {
      value = await post<Profile>('/desktop/personal', payload)
    }
    profile.value = value
    if (action === 'avatar.get') avatar.value = value.avatar
    return value
  }

  function serialize<T,>(work: () => Promise<T>) {
    const request = pending.then(work)
    pending = request.then(() => {}, () => {})
    return request
  }

  function enqueue(work: () => Promise<void>) {
    return serialize(async () => {
      error.value = ''
      try {
        await work()
      } catch (e) {
        error.value = e instanceof Error ? e.message : '个人空间操作失败，请重试'
      }
    })
  }

  function updateProfile(work: () => Promise<void>) {
    if (busy.value) return Promise.resolve()
    busy.value = true
    return enqueue(work).finally(() => (busy.value = false))
  }

  function importDesktop() {
    return updateProfile(async () => {
      const legacy = await post<Profile>('/desktop/personal', { action: 'avatar.get' })
      await call('profile.import', {
        favorite: legacy.favorite,
        like: legacy.like,
        search: legacy.search?.items || [],
        recent: legacy.recent?.items || [],
      })
      if (!avatar.value && legacy.avatar) {
        const image = /^data:(image\/(?:jpeg|png|webp));base64,([A-Za-z0-9+/=]+)$/.exec(
          legacy.avatar,
        )
        if (image) {
          await call('avatar.set', { mime: image[1], base64: image[2] })
          await call('avatar.get')
        }
      }
    })
  }

  async function loadProfile() {
    const value = await call('profile.get')
    if (value.active) await call('avatar.get')
  }

  function load() {
    return updateProfile(async () => {
      if (cloud) {
        if (logoutPending.value || (cloud === 'web' && storedLogout())) {
          await finishLogout()
          return
        }
        try {
          const status = await api<Session>('/account/auth/session', accountOptions())
          if (logoutPending.value || (cloud === 'web' && storedLogout())) return
          remember(status.email)
          accountStatus.value = 'ready'
        } catch (problem) {
          accountStatus.value = 'unavailable'
          throw problem
        }
        if (!email.value) return
      }
      await loadProfile()
    })
  }

  function enable(file?: File) {
    return updateProfile(async () => {
      const payload = file ? await avatarPayload(file) : null
      if (!active.value) await call('profile.enable')
      if (payload) {
        await call('avatar.set', payload)
        await call('avatar.get')
      }
    })
  }

  function marked(kind: MarkKind, song: SavedSong) {
    return profile.value?.[kind].some((item) => item.key === songKey(song)) || false
  }

  function mark(kind: MarkKind, song: SavedSong, value = !marked(kind, song)) {
    const key = kind + ':' + songKey(song)
    if (marksPending.value.has(key)) return Promise.resolve()
    marksPending.value.add(key)
    return enqueue(async () => {
      await call('mark.set', { kind, value, song: savedSong(song), opId: crypto.randomUUID() })
    }).finally(() => marksPending.value.delete(key))
  }

  function history(kind: HistoryKind, operation: object) {
    if (!active.value) return Promise.resolve()
    return enqueue(async () => {
      const value = await call('history.sync', {
        kind,
        epoch: profile.value?.[kind].epoch || 0,
        ops: [{ id: crypto.randomUUID(), ...operation }],
      })
      if (value.conflict) error.value = '记录已更新，请重新操作'
    })
  }

  const recordSearch = (query: string) => history('search', { type: 'put', query, at: Date.now() })
  const recordRecent = (song: SavedSong, sourceName: string, at: number) =>
    history('recent', { type: 'put', song: savedSong(song), sourceName, at })
  const removeHistory = (kind: HistoryKind, key: string) => history(kind, { type: 'remove', key })
  const clearHistory = (kind: HistoryKind) => history(kind, { type: 'clear' })

  return {
    profile,
    active,
    avatar,
    error,
    busy,
    marksPending,
    email,
    recoveryCode,
    accountStatus,
    logoutPending,
    configureCloud,
    syncLogout,
    sendCode,
    signIn,
    logout,
    importDesktop,
    load,
    enable,
    marked,
    mark,
    recordSearch,
    recordRecent,
    removeHistory,
    clearHistory,
  }
})
