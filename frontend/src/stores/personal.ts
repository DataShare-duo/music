import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { ApiError, post } from '../api'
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
  email: string
  access_token: string
  refresh_token: string
  recovery_code?: string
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
  let cloud = false
  let session: Session | undefined
  let pending = Promise.resolve()

  function remember(value?: Session) {
    session = value
    email.value = value?.email || ''
    if (value)
      sessionStorage.setItem(
        'listen.session',
        JSON.stringify({
          email: value.email,
          access_token: value.access_token,
          refresh_token: value.refresh_token,
        }),
      )
    else {
      sessionStorage.removeItem('listen.session')
      profile.value = undefined
      avatar.value = ''
      recoveryCode.value = ''
    }
  }

  function configureCloud() {
    cloud = true
    try {
      const cached = JSON.parse(
        sessionStorage.getItem('listen.session') || 'null',
      ) as Session | null
      if (cached?.access_token && cached.refresh_token && cached.email) remember(cached)
    } catch {
      remember()
    }
  }

  const auth = '/mobile/v1/auth/'
  const sendCode = (email: string, password: string) =>
    post<{ email: string; registration_id: string }>(auth + 'register', { email, password })

  async function signIn(action: 'login' | 'verify' | 'recover', data: object) {
    const value = await post<Session>(auth + action, data)
    remember(value)
    recoveryCode.value = value.recovery_code || ''
    await load()
  }

  async function authorized<T>(path: string, data: object): Promise<T> {
    const current = session
    if (!current) throw new Error('请登录个人空间')
    const send = (token: string) =>
      post<T>(path, data, { headers: { Authorization: 'Bearer ' + token } })
    try {
      return await send(current.access_token)
    } catch (error) {
      if (!(error instanceof ApiError) || error.code !== 'invalid_session' || session !== current)
        throw error
      try {
        const next = await post<Session>(auth + 'refresh', { refresh_token: current.refresh_token })
        if (session !== current) throw new Error('登录已切换')
        remember(next)
        return await send(next.access_token)
      } catch (refreshError) {
        if (
          session === current &&
          refreshError instanceof ApiError &&
          refreshError.code === 'invalid_session'
        )
          remember()
        throw refreshError
      }
    }
  }

  function logout() {
    return enqueue(async () => {
      try {
        if (session) await authorized(auth + 'logout', {})
      } finally {
        remember()
      }
    })
  }

  async function call(action: string, data: object = {}) {
    const payload = { action, data }
    const value = cloud
      ? (await authorized<{ data: Profile }>('/mobile/v1/personal', payload)).data
      : await post<Profile>('/desktop/personal', payload)
    profile.value = value
    if (action === 'avatar.get') avatar.value = value.avatar
    return value
  }

  function enqueue(work: () => Promise<void>) {
    const request = pending.then(async () => {
      error.value = ''
      try {
        await work()
      } catch (e) {
        error.value = e instanceof Error ? e.message : '个人空间操作失败，请重试'
      }
    })
    pending = request
    return request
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

  function load() {
    if (cloud && !session) return Promise.resolve()
    return updateProfile(async () => {
      const value = await call('profile.get')
      if (value.active) await call('avatar.get')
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
    configureCloud,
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
